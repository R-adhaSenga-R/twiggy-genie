"""Streaming chat with Genie, and live order updates, as server-sent events."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import anyio.to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent.genie import run_turn, start_conversation
from app.agent.models import build_model
from app.api.deps import AnyUser, Db, RateLimit, SessionUser
from app.config import get_settings
from app.db import new_session
from app.errors import AppError
from app.models import ChatMessage, Conversation, User
from app.schemas import OrderView
from app.services import orders

log = logging.getLogger("twiggy.chat")
router = APIRouter(prefix="/api")
chat_limit = RateLimit(calls=20, seconds=60)
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

_running: set[str] = set()  # users with a reply in progress
_tasks: set[asyncio.Task] = set()  # keeps background tasks alive


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = None


class ChatLine(BaseModel):
    role: str
    text: str
    trace: list[dict[str, Any]]


class ChatHistory(BaseModel):
    conversation_id: str | None
    messages: list[ChatLine]


def _event(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/chat")
def latest_chat(db: Db, user: SessionUser) -> ChatHistory:
    conversation_id = db.scalar(
        select(Conversation.id)
        .where(Conversation.user_id == user.id, Conversation.turn > 0)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id)
    )
    return ChatHistory(
        conversation_id=conversation_id,
        messages=[ChatLine(role=m.role, text=m.text, trace=m.trace) for m in rows],
    )


@router.post("/chat", dependencies=[Depends(chat_limit)])
async def chat(body: ChatIn, request: Request, user: SessionUser, db: Db) -> StreamingResponse:
    user_id = user.id
    db.close()  # do not hold a database connection while the reply streams
    if user_id in _running:
        raise AppError("GENIE_REPLYING", "Genie is still replying to your last message.")
    settings = get_settings()
    model = getattr(request.app.state, "model", None) or build_model(settings)
    mcp_url = getattr(request.app.state, "mcp_url", None) or settings.genie_mcp_url
    _running.add(user_id)
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def work() -> None:
        """Runs to the end even if the browser disconnects, so that the turn is saved."""
        try:
            conversation_id = body.conversation_id or await anyio.to_thread.run_sync(
                start_conversation, user_id, model
            )
            await queue.put({"type": "start", "conversation_id": conversation_id})
            await run_turn(model, mcp_url, user_id, conversation_id, body.message, queue.put)
            await queue.put({"type": "done"})
        except AppError as exc:
            await queue.put({"type": "error", "code": exc.code, "message": exc.message})
        except Exception:
            log.exception("chat turn failed")
            await queue.put(
                {"type": "error", "code": "GENIE_FAILED", "message": "Something went wrong."}
            )
        finally:
            _running.discard(user_id)
            await queue.put(None)

    task = asyncio.create_task(work())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    async def events() -> AsyncIterator[str]:
        while (event := await queue.get()) is not None:
            yield _event(event)

    return StreamingResponse(events(), media_type="text/event-stream", headers=STREAM_HEADERS)


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user: AnyUser, db: Db) -> StreamingResponse:
    """Send the order each time its status changes, until it is delivered or cancelled."""
    user_id = user.id
    db.close()

    def read() -> OrderView:
        with new_session() as session:
            return orders.track(session, session.get_one(User, user_id), order_id)

    first = await anyio.to_thread.run_sync(read)  # a wrong id fails here with a normal 404

    async def events() -> AsyncIterator[str]:
        view, sent = first, None
        while True:
            if view.status != sent:
                sent = view.status
                yield _event(view.model_dump(mode="json"))
            if sent in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(1)
            view = await anyio.to_thread.run_sync(read)

    return StreamingResponse(events(), media_type="text/event-stream", headers=STREAM_HEADERS)
