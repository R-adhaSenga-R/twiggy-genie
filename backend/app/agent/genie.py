"""The agent loop: model -> tools -> model, until the model has nothing left to call.

Genie is an ordinary MCP client. The only thing it adds is one check in code: place_order runs
only after the user has replied to the preview (see consent.py).
"""

import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import anyio
import anyio.to_thread
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.agent.consent import order_block_reason, refuses_consent
from app.agent.language import reply_language
from app.agent.models import ChatModel, Reply, ToolCall, ToolOutput, ToolSpec, Usage
from app.agent.prompt import SYSTEM, turn_context
from app.agent.swap import swap_block_reason
from app.agent.trace import describe
from app.config import get_settings
from app.db import new_session
from app.errors import AppError
from app.models import ChatMessage, Conversation, Dish, User
from app.services import carts, orders, users

log = logging.getLogger("twiggy.agent")
MAX_STEPS = 12
MAX_TURNS = 60

Emit = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class TurnResult:
    text: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0
    done: str | None = None  # an order was placed or cancelled in this turn, in words


@dataclass
class _State:
    context: str
    token: str
    turn: int
    history: list[dict[str, Any]]
    confirmations: dict[str, int]
    in_cart: dict[str, str]  # id and name of each dish before this turn
    latest: tuple[str, str] | None = None  # id and status of the latest order before this turn
    in_order_step: bool = False  # an order step has started and its answer is not here yet
    settled: int = 0  # length of the history in which every tool call has its result


def start_conversation(user_id: str, model: ChatModel) -> str:
    with new_session() as db:
        conversation = Conversation(
            user_id=user_id, provider=model.provider, history=[], confirmations={}
        )
        db.add(conversation)
        db.commit()
        return conversation.id


def _load(user_id: str, conversation_id: str, model: ChatModel, message: str) -> _State:
    with new_session() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None or conversation.user_id != user_id:
            raise AppError("CHAT_NOT_FOUND", "This chat was not found.", 404)
        if conversation.provider != model.provider or conversation.turn >= MAX_TURNS:
            raise AppError("CHAT_ENDED", "This chat has ended. Please start a new one.")
        user = db.get_one(User, user_id)
        latest = orders.latest(db, user)
        cart = carts.view(db, user)
        earlier = db.scalars(
            select(ChatMessage.text)
            .where(ChatMessage.conversation_id == conversation_id, ChatMessage.role == "user")
            .order_by(ChatMessage.id.desc())
            .limit(20)
        ).all()
        return _State(
            context=turn_context(
                user,
                cart,
                reply_language(message, earlier),
                latest,  # so it is known even if an earlier turn was lost
            ),
            token=users.issue_token(db, user, "agent"),
            turn=conversation.turn + 1,
            history=list(conversation.history),
            confirmations=dict(conversation.confirmations),
            in_cart={i.dish_id: i.name for i in cart.items},
            latest=(latest.order_id, latest.status) if latest else None,
        )


def _save(conversation_id: str, state: _State, message: str, result: TurnResult) -> None:
    with new_session() as db:
        conversation = db.get_one(Conversation, conversation_id)
        conversation.history = state.history
        conversation.confirmations = state.confirmations
        conversation.turn = state.turn
        db.add(ChatMessage(conversation_id=conversation_id, role="user", text=message, trace=[]))
        db.flush()
        db.add(
            ChatMessage(
                conversation_id=conversation_id, role="genie", text=result.text, trace=result.trace
            )
        )
        db.commit()


def _forget_questions(conversation_id: str) -> None:
    """The user asked for something else and got no answer, so a later yes must not order.

    Without this, "swap the paneer", an error and then "yes" would order the paneer.
    """
    with new_session() as db:
        db.get_one(Conversation, conversation_id).confirmations = {}
        db.commit()


def _drop_token(token: str) -> None:
    try:
        with new_session() as db:
            users.delete_token(db, token)
    except SQLAlchemyError:  # it runs out by itself in a few minutes, so the reply can go on
        log.exception("could not remove the agent token")


def _found_done(user_id: str, before: tuple[str, str] | None) -> str | None:
    """Look in the database, in case the answer to an order step was lost."""
    with new_session() as db:
        now = orders.latest(db, db.get_one(User, user_id))
    if now is None:
        return None
    if before is None or now.order_id != before[0]:
        return f"Your order {now.order_id} is placed."
    if now.status == "CANCELLED" != before[1]:
        return f"Order {now.order_id} is cancelled."
    return None


def _done(name: str, data: dict[str, Any] | None) -> str | None:
    """Words for a step that cannot be repeated, in case the model fails right after it."""
    if name == "place_order" and data and data.get("order"):
        return f"Your order {data['order']['order_id']} is placed."
    if name == "cancel_order" and data:
        return f"Order {data['order_id']} is cancelled."
    return None


def _dish_name(dish_id: str) -> str:
    with new_session() as db:
        dish = db.get(Dish, dish_id)
        return dish.name if dish else ""


def _offer_key(cart: dict[str, Any]) -> str:
    """Identifies what the user was told about a cart: dishes, total, time and warnings."""
    told = {
        "restaurant": (cart["restaurant"] or {}).get("id"),
        "items": sorted([i["dish_id"], i["quantity"], i["unit_price"]] for i in cart["items"]),
        "eta": cart["eta_minutes"],
        "allergens": cart["allergens_avoided"],
        "warnings": sorted(w["code"] for w in cart["warnings"]),
    }
    return "offer_" + hashlib.sha256(json.dumps(told).encode()).hexdigest()[:32]


async def _over_limit_offer(mcp: Client, state: _State) -> str:
    """The cart is above the limit that the user gave, so they are asked about the new total.

    Remember exactly which cart that question is about. If the next message is a yes and nothing
    has changed, the same question need not be asked again (see _run_tool).
    """
    result = await mcp.call_tool("view_cart", {})
    cart = result.structured_content
    if result.is_error or [i["code"] for i in cart["blocking_issues"]] != ["OVER_STATED_LIMIT"]:
        return ""
    state.confirmations[_offer_key(cart)] = state.turn
    items = ", ".join(f"{i['quantity']} x {i['name']}" for i in cart["items"])
    warnings = " ".join(w["message"] for w in cart["warnings"])
    return (
        f" Tell the user all of this and ask for a yes to order it: {items}, total "
        f"₹{cart['total']:,}, about {cart['eta_minutes']} minutes. {warnings}"
    )


async def _run_tool(
    mcp: Client, call: ToolCall, state: _State, message: str
) -> tuple[ToolOutput, dict[str, Any] | None]:
    if call.name == "place_order":
        blocked = order_block_reason(
            str(call.args.get("confirmation_id", "")), state.confirmations, state.turn, message
        )
        if blocked:
            return ToolOutput(call, blocked, is_error=True), None

    if call.name == "add_to_cart" and state.in_cart:
        dish_id = str(call.args.get("dish_id", "")).strip().upper()
        name = await anyio.to_thread.run_sync(_dish_name, dish_id)
        if blocked := swap_block_reason(message, dish_id, name, state.in_cart):
            return ToolOutput(call, blocked, is_error=True), None

    state.in_order_step = call.name in ("place_order", "cancel_order")
    result = await mcp.call_tool(call.name, call.args)
    state.in_order_step = False
    if result.is_error:
        text = " ".join(c.text for c in result.content if c.type == "text")
        text = text.removeprefix(f"Error executing tool {call.name}: ")
        if call.name == "preview_order" and text.startswith("OVER_STATED_LIMIT"):
            text += await _over_limit_offer(mcp, state)
        return ToolOutput(call, text, is_error=True), None

    data = result.structured_content
    if data.get("confirmation_id"):  # from preview_order, or a second confirmation
        asked_in = state.turn
        if call.name == "preview_order":
            offered_in = state.confirmations.get(_offer_key(data["cart"]))
            if offered_in == state.turn - 1:  # the user is answering that very question now
                asked_in = offered_in
        state.confirmations[data["confirmation_id"]] = asked_in
    return ToolOutput(call, json.dumps(data, ensure_ascii=False, separators=(",", ":"))), data


async def _loop(
    mcp: Client, model: ChatModel, state: _State, message: str, emit: Emit, result: TurnResult
) -> None:
    tools = [
        ToolSpec(t.name, t.description or "", t.input_schema)
        for t in (await mcp.list_tools()).tools
    ]
    state.settled = len(state.history)
    for _ in range(MAX_STEPS):
        reply: Reply | None = None
        started = False
        async for piece in model.stream(SYSTEM, state.history, tools):
            if isinstance(piece, Reply):
                reply = piece
                continue
            if not started and result.text:
                piece = "\n\n" + piece
            started = True
            result.text += piece
            await emit({"type": "text", "text": piece})
        assert reply is not None
        state.history.append(reply.message)
        result.usage.add(reply.usage)
        if not reply.calls:
            if not result.text.strip():
                raise AppError("GENIE_STOPPED", "Genie had no answer. Please try again.", 502)
            return

        outputs = []
        for index, call in enumerate(reply.calls):  # in order, because cart changes depend on it
            step_id = f"{len(state.history)}-{index}"
            await emit({"type": "tool_start", "id": step_id, "name": call.name})
            output, data = await _run_tool(mcp, call, state, message)
            outputs.append(output)
            step = {
                "id": step_id,
                "name": call.name,
                "args": call.args,
                "ok": not output.is_error,
                "summary": describe(call.name, call.args, data),
                "error": output.text if output.is_error else None,
            }
            result.trace.append(step)
            result.done = _done(call.name, data) or result.done
            await emit({"type": "tool_end", **step, "result": data})
        state.history.append(model.tool_message(outputs))
        state.settled = len(state.history)
    raise AppError("GENIE_STOPPED", "Genie took too many steps. Please try a simpler request.", 502)


async def run_turn(
    model: ChatModel, mcp_url: str, user_id: str, conversation_id: str, message: str, emit: Emit
) -> TurnResult:
    """Answer one user message.

    A failed turn is not saved, so the history stays valid. The exception is a turn that already
    placed or cancelled an order: the user must hear about that, and Genie must remember it.
    """
    began = time.perf_counter()
    result = TurnResult()
    state = await anyio.to_thread.run_sync(_load, user_id, conversation_id, model, message)
    state.history.append(model.user_message(f"{state.context}\n\n{message}"))
    failure: AppError | None = None
    try:
        headers = {"Authorization": f"Bearer {state.token}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=30) as http,
            Client(streamable_http_client(mcp_url, http_client=http)) as mcp,
        ):
            # Errors are kept out of the client's task group, which would wrap them.
            try:
                with anyio.fail_after(get_settings().turn_seconds):
                    await _loop(mcp, model, state, message, emit, result)
            except AppError as exc:
                failure = exc
            except TimeoutError:
                failure = AppError("GENIE_BUSY", "Genie took too long. Please try again.", 503)
            except Exception:
                log.exception("turn failed")
                failure = AppError("GENIE_FAILED", "Something went wrong. Please try again.", 500)
    finally:
        await anyio.to_thread.run_sync(_drop_token, state.token)
    if failure:
        if state.in_order_step:
            await anyio.sleep(1)  # the server may still be finishing it
            result.done = await anyio.to_thread.run_sync(_found_done, user_id, state.latest)
        if not result.done:
            if refuses_consent(message):
                await anyio.to_thread.run_sync(_forget_questions, conversation_id)
            raise failure
        log.warning("reply cut short after an order step: %s", failure.code)
        piece = f"\n\n{result.done}" if result.text else result.done
        result.text += piece
        del state.history[state.settled :]
        state.history.append(model.assistant_message(result.done))
        await emit({"type": "text", "text": piece})
    result.seconds = time.perf_counter() - began
    await anyio.to_thread.run_sync(_save, conversation_id, state, message, result)
    log.info("turn done: %d tools, %.1fs", len(result.trace), result.seconds)
    return result
