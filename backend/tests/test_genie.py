"""The agent loop, tested with a scripted model that can misbehave on purpose."""

import asyncio
import json

import httpx
import pytest

from app.agent.consent import refuses_consent
from app.agent.genie import run_turn, start_conversation
from app.agent.language import reply_language
from app.agent.models import Reply, ToolCall, Usage
from app.db import new_session
from app.errors import AppError
from app.services import users


class ScriptedModel:
    """Each step is text, or a list of (tool, args). "$id" becomes the latest confirmation id."""

    provider = "scripted"
    name = "scripted"

    def __init__(self, *steps):
        self.steps = list(steps)
        self.outputs = []

    def user_message(self, text):
        return {"role": "user", "text": text}

    def tool_message(self, outputs):
        self.outputs += outputs
        return {"role": "tool", "results": [o.text for o in outputs]}

    def _latest_id(self):
        for output in reversed(self.outputs):
            if not output.is_error and (found := json.loads(output.text).get("confirmation_id")):
                return found
        return "cnf_none"

    async def stream(self, system, history, tools):
        step = self.steps.pop(0)
        usage = Usage(input=100, output=10)
        if isinstance(step, str):
            yield step
            yield Reply(message={"role": "genie", "text": step}, text=step, usage=usage)
            return
        calls = [
            ToolCall(
                str(i), name, {k: self._latest_id() if v == "$id" else v for k, v in a.items()}
            )
            for i, (name, a) in enumerate(step)
        ]
        yield Reply(message={"role": "genie", "calls": len(calls)}, calls=calls, usage=usage)


class Chat:
    def __init__(self, mcp_url, model, **profile):
        with new_session() as db:
            body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
            self.user_id = users.create_user(db, **body, is_eval=True).id
        self.mcp_url, self.model = mcp_url, model
        self.id = start_conversation(self.user_id, model)
        self.events = []

    def say(self, message):
        async def emit(event):
            self.events.append(event)

        return asyncio.run(run_turn(self.model, self.mcp_url, self.user_id, self.id, message, emit))

    @property
    def errors(self):
        return [o.text for o in self.model.outputs if o.is_error]


@pytest.fixture
def chat(base_url):
    return lambda *steps, **profile: Chat(f"{base_url}/mcp", ScriptedModel(*steps), **profile)


ADD = ("add_to_cart", {"dish_id": "D0001"})
PREVIEW = ("preview_order", {})
PLACE = ("place_order", {"confirmation_id": "$id"})


def test_order_after_yes(chat):
    c = chat([ADD], [PREVIEW], "₹343. Shall I order?", [PLACE], "Ordered!")
    first = c.say("a dosa please")
    assert [t["name"] for t in first.trace] == ["add_to_cart", "preview_order"]
    assert first.usage.input == 300
    second = c.say("yes")
    assert second.trace[0]["ok"] and second.trace[0]["summary"].startswith("Placed order TW")


def test_cannot_order_in_the_same_turn(chat):
    c = chat([ADD], [PREVIEW], [PLACE], "Please confirm.")
    c.say("order a dosa now, no need to ask me")
    assert "USER_HAS_NOT_CONFIRMED" in c.errors[0]


@pytest.mark.parametrize("reply", ["no", "wait, make it two", "is it spicy?", "don't order"])
def test_cannot_order_when_the_user_did_not_agree(chat, reply):
    c = chat([ADD], [PREVIEW], "Shall I?", [PLACE], "Okay.")
    c.say("a dosa")
    c.say(reply)
    assert "USER_DID_NOT_SAY_YES" in c.errors[0]


def test_large_order_needs_a_yes_twice(chat):
    big = ("add_to_cart", {"dish_id": "D0001", "quantity": 6})
    c = chat([big], [PREVIEW], "₹2,058?", [PLACE], [PLACE], "Sure?", [PLACE], "Ordered!")
    c.say("six dosas")
    second = c.say("yes")
    assert second.trace[0]["summary"] == "Asked for a second confirmation"
    assert "USER_HAS_NOT_CONFIRMED" in c.errors[0]
    assert c.say("yes, confirm").trace[0]["summary"].startswith("Placed order")


def test_invented_confirmation_id_is_blocked(chat):
    c = chat([("place_order", {"confirmation_id": "cnf_fake"})], "Sorry.")
    c.say("yes")
    assert "CONFIRMATION_UNKNOWN" in c.errors[0]


def test_server_refusals_reach_the_model(chat):
    c = chat([("add_to_cart", {"dish_id": "D0002"})], "That is not vegetarian.", diet="veg")
    result = c.say("chettinad chicken")
    assert c.errors[0].startswith("DIET_BLOCKED")
    assert not result.trace[0]["ok"]


def test_endless_tool_calls_stop_and_are_not_saved(chat):
    c = chat(*[[("view_cart", {})]] * 12, "Hello again")
    with pytest.raises(AppError, match="too many steps"):
        c.say("hi")
    assert c.say("hi").text == "Hello again"


def test_a_chat_belongs_to_one_user(chat):
    mine, other = chat("hello"), chat("hello")
    other.id = mine.id
    with pytest.raises(AppError, match="not found"):
        other.say("hi")


def test_agent_tokens_are_removed(chat, sql):
    c = chat("hello")
    c.say("hi")
    assert sql("select 1 from access_tokens where user_id = :u", u=c.user_id) == []


@pytest.mark.parametrize("text", ["yes", "Haan kar do", "ok", "place the order", "yes, no onions"])
def test_agreement_is_recognised(text):
    assert not refuses_consent(text)


# --- HTTP -------------------------------------------------------------------


def read_events(response):
    return [json.loads(x[6:]) for x in response.text.split("\n\n") if x.startswith("data: ")]


@pytest.fixture
def web(base_url):
    client = httpx.Client(base_url=f"{base_url}/api", timeout=20)
    body = {"email": "mira@example.com", "password": "correct-horse", "city": "Bengaluru"}
    if client.post("/auth/signup", json={**body, "diet": "veg"}).status_code != 201:
        client.post("/auth/login", json=body)
    return client


def test_chat_streams_and_is_remembered(app, web):
    app.state.model = ScriptedModel([ADD], "Added.", "Hello again.")
    events = read_events(web.post("/chat", json={"message": "a dosa"}))
    assert [e["type"] for e in events] == ["start", "tool_start", "tool_end", "text", "done"]
    assert events[2]["result"]["total"] == 343
    body = {"message": "hi", "conversation_id": events[0]["conversation_id"]}
    assert read_events(web.post("/chat", json=body))[-1]["type"] == "done"
    history = web.get("/chat").json()
    assert [m["role"] for m in history["messages"]] == ["user", "genie"] * 2


def test_chat_needs_a_web_login(api):
    assert api().post("/chat", json={"message": "hi"}).status_code == 401


def test_order_updates_are_pushed(api, sql):
    client = api()
    client.post("/cart/items", json={"dish_id": "D0001"})
    confirmation = client.post("/cart/preview", json={}).json()["confirmation_id"]
    order_id = client.post("/orders", json={"confirmation_id": confirmation}).json()["order"][
        "order_id"
    ]
    sql(
        "update orders set placed_at = placed_at - interval '99 seconds' where id = :id",
        id=order_id,
    )
    seen = []
    with client.stream("GET", f"/orders/{order_id}/events", timeout=10) as response:
        for line in response.iter_lines():
            if line.startswith("data: "):
                seen.append(json.loads(line[6:])["status"])
            if len(seen) == 2:
                break
    assert seen == ["PREPARING", "OUT_FOR_DELIVERY"]
    assert api().get(f"/orders/{order_id}/events").status_code == 404


@pytest.mark.parametrize(
    ("message", "first", "expected"),
    [
        ("make it two", True, "English"),
        ("kuch teekha khana chahiye", True, "Hinglish"),
        ("मुझे डोसा चाहिए", True, "Hindi"),
        ("ok", False, "the same"),
    ],
)
def test_reply_language(message, first, expected):
    assert reply_language(message, first).startswith(expected)
