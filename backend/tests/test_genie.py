"""The agent loop, tested with a scripted model that can misbehave on purpose."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.agent.consent import refuses_consent
from app.agent.genie import run_turn, start_conversation
from app.agent.language import BUTTONS, reply_language
from app.agent.models import Reply, ToolCall, Usage
from app.agent.swap import swap_block_reason
from app.api import chat as chat_api
from app.api.deps import RateLimit
from app.config import get_settings
from app.db import new_session
from app.errors import AppError
from app.services import orders, users
from tests.test_commerce import account


class ScriptedModel:
    """Each step is text, a list of (tool, args), or an error to raise.

    "$id" becomes the latest confirmation id.
    """

    provider = "scripted"
    name = "scripted"

    def __init__(self, *steps):
        self.steps = list(steps)
        self.outputs = []

    def user_message(self, text):
        return {"role": "user", "text": text}

    def assistant_message(self, text):
        return {"role": "genie", "text": text}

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
        if isinstance(step, Exception):
            raise step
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


LIMITED = ("preview_order", {"max_total": 400})
RAISED = ("preview_order", {"max_total": 686})
TWO = ("update_cart_item", {"dish_id": "D0001", "quantity": 2})


def test_one_yes_is_enough_after_a_question_about_the_limit(chat, sql):
    c = chat(
        [ADD], [LIMITED], "₹343?", [TWO], [LIMITED], "₹686, order it?", [RAISED], [PLACE], "Ok!"
    )
    c.say("a dosa under 400")
    c.say("make it two")
    assert "2 x Mysore Masala Dosa, total ₹686" in c.errors[0]  # what Genie must tell the user
    assert c.say("yes").trace[1]["summary"].startswith("Placed order")
    assert sql("select total from orders where user_id = :u", u=c.user_id) == [(686,)]


@pytest.mark.parametrize("change", [ADD, ("add_to_cart", {"dish_id": "D0004"})])
def test_a_yes_about_the_limit_counts_only_for_the_same_cart(chat, sql, change):
    any_limit = ("preview_order", {"max_total": 5000})
    c = chat([ADD], [TWO], [LIMITED], "₹686?", [change], [any_limit], [PLACE], "Please check.")
    c.say("two dosas under 400")
    c.say("yes")
    assert "USER_HAS_NOT_CONFIRMED" in c.errors[-1]
    assert sql("select 1 from orders where user_id = :u", u=c.user_id) == []


@pytest.mark.parametrize("reply", ["no", "yes but one only", "is it spicy?"])
def test_the_limit_question_still_needs_a_clear_yes(chat, sql, reply):
    c = chat([ADD], [TWO], [LIMITED], "₹686?", [RAISED], [PLACE], "Okay.")
    c.say("two dosas under 400")
    c.say(reply)
    assert "USER_DID_NOT_SAY_YES" in c.errors[-1]
    assert sql("select 1 from orders where user_id = :u", u=c.user_id) == []


def test_a_yes_about_the_limit_does_not_count_later(chat, sql):
    c = chat([ADD], [TWO], [LIMITED], "₹686?", "It is mild.", [RAISED], [PLACE], "Shall I?")
    c.say("two dosas under 400")
    c.say("is it spicy?")
    c.say("ok")  # may only mean "I see"
    assert "USER_HAS_NOT_CONFIRMED" in c.errors[-1]
    assert sql("select 1 from orders where user_id = :u", u=c.user_id) == []


def test_a_large_order_over_the_limit_still_needs_two_yeses(chat, sql):
    six = ("update_cart_item", {"dish_id": "D0001", "quantity": 6})
    raised = ("preview_order", {"max_total": 2058})
    c = chat([ADD], [six], [LIMITED], "₹2,058?", [raised], [PLACE], [PLACE], "Sure?")
    c.say("six dosas under 400")
    c.say("yes")
    assert "USER_HAS_NOT_CONFIRMED" in c.errors[-1]
    assert sql("select 1 from orders where user_id = :u", u=c.user_id) == []


def test_invented_confirmation_id_is_blocked(chat):
    c = chat([("place_order", {"confirmation_id": "cnf_fake"})], "Sorry.")
    c.say("yes")
    assert "CONFIRMATION_UNKNOWN" in c.errors[0]


def test_server_refusals_reach_the_model(chat):
    c = chat([("add_to_cart", {"dish_id": "D0002"})], "That is not vegetarian.", diet="veg")
    result = c.say("chettinad chicken")
    assert c.errors[0].startswith("DIET_BLOCKED")
    assert not result.trace[0]["ok"]


def test_endless_tool_calls_stop_and_are_not_saved(chat, sql):
    c = chat(*[[("view_cart", {})]] * 12, "Hello again")
    with pytest.raises(AppError, match="too many steps"):
        c.say("hi")
    assert saved_history(sql, c) == []
    assert sql("select 1 from chat_messages where conversation_id = :c", c=c.id) == []
    assert sql("select 1 from access_tokens where user_id = :u", u=c.user_id) == []
    assert c.say("hi").text == "Hello again"


BUSY = AppError("GENIE_BUSY", "Genie is busy right now.", 503)


def saved_history(sql, chat):
    return sql("select history from conversations where id = :c", c=chat.id)[0][0]


def test_an_order_is_reported_even_if_the_model_fails_right_after_it(chat, sql):
    c = chat([ADD], [PREVIEW], "Shall I?", [PLACE], BUSY, "You are welcome.")
    c.say("a dosa")
    reply = c.say("yes").text
    order_id = sql("select id from orders where user_id = :u", u=c.user_id)[0][0]
    assert reply == f"Your order {order_id} is placed."
    assert c.events[-1] == {"type": "text", "text": reply}
    # Genie remembers it too, so it does not offer the same order again.
    assert saved_history(sql, c)[-1] == {"role": "genie", "text": reply}
    assert c.say("thanks").text == "You are welcome."


def test_history_stays_valid_if_a_turn_breaks_between_two_tool_calls(chat, sql):
    broken = ("view_cart", {"not_json": object()})
    c = chat([ADD], [PREVIEW], "Shall I?", [PLACE, broken])
    c.say("a dosa")
    assert "is placed" in c.say("yes").text
    *_, question, note = saved_history(sql, c)
    assert question["role"] == "user" and note["role"] == "genie"  # no call without its result


def test_an_order_is_reported_even_if_its_answer_comes_too_late(chat, monkeypatch):
    c = chat([ADD], [PREVIEW], "Shall I?", [PLACE], "Never said.")
    c.say("a dosa")
    real = orders.place

    def slow(*args):
        result = real(*args)
        time.sleep(1.5)
        return result

    monkeypatch.setattr(orders, "place", slow)
    monkeypatch.setattr(get_settings(), "turn_seconds", 1)
    assert "is placed" in c.say("yes").text


def test_a_failure_before_the_order_is_still_an_error(chat, sql):
    c = chat([ADD], BUSY)
    with pytest.raises(AppError, match="busy"):
        c.say("a dosa")
    assert saved_history(sql, c) == []


def test_a_yes_after_a_failed_request_does_not_order_the_old_dish(chat, sql):
    c = chat([ADD], [PREVIEW], "Shall I?", BUSY, [PLACE], "Shall I order the old dish?")
    c.say("a dosa")
    with pytest.raises(AppError, match="busy"):
        c.say("swap it for something less spicy")
    c.say("yes")
    assert "CONFIRMATION_UNKNOWN" in c.errors[-1]
    assert sql("select 1 from orders where user_id = :u", u=c.user_id) == []


def test_a_yes_can_be_sent_again_after_a_failure(chat):
    c = chat([ADD], [PREVIEW], "Shall I?", BUSY, [PLACE], "Done.")
    c.say("a dosa")
    with pytest.raises(AppError, match="busy"):
        c.say("yes")
    assert c.say("yes").trace[0]["summary"].startswith("Placed order")


@pytest.mark.parametrize(
    ("message", "new_id", "new_name", "blocked"),
    [
        ("swap the dosa for something less spicy", "D2", "Masala Dosa (Large)", True),
        ("swap the dosa for something less spicy", "D2", "Masala Dosa (Combo)", True),
        ("isko badal do, kam teekha chahiye", "D2", "Masala Dosa", True),
        ("swap the dosa for something less spicy", "D2", "Idli Sambar", False),
        ("swap it for the large one", "D2", "Masala Dosa (Large)", False),
        ("add one more", "D2", "Masala Dosa (Large)", False),
        ("swap the coke for a coffee", "D1", "Masala Dosa (Combo)", False),  # that one stays
    ],
)
def test_a_swap_brings_a_different_dish(message, new_id, new_name, blocked):
    in_cart = {"D1": "Masala Dosa (Combo)"}
    assert bool(swap_block_reason(message, new_id, new_name, in_cart)) == blocked


def test_genie_must_pick_again_after_a_poor_swap(chat, sql):
    remove = ("update_cart_item", {"dish_id": "D0008", "quantity": 0})
    c = chat(
        [("add_to_cart", {"dish_id": "D0008"})], "Added.",
        [remove, ("add_to_cart", {"dish_id": "D0019"})], [("add_to_cart", {"dish_id": "D0013"})],
        "Swapped.",
    )  # fmt: skip
    c.say("a masala dosa")
    c.say("swap it for something less spicy")
    assert c.errors[0].startswith("SAME_DISH")
    rows = sql("select dish_id from cart_items where user_id = :u", u=c.user_id)
    assert rows == [("D0013",)]


def test_genie_is_told_about_the_latest_order(chat, sql):
    c = chat([ADD], [PREVIEW], "Shall I?", [PLACE], "Done.", "Yes, it is on its way.")
    c.say("a dosa")
    c.say("yes")
    c.say("did it work?")
    contexts = [m["text"] for m in saved_history(sql, c) if m["role"] == "user"]
    assert "Latest order: none" in contexts[0]
    assert "Latest order: TW" in contexts[2] and "₹343, PLACED" in contexts[2]


def test_odd_arguments_go_back_to_the_model(chat):
    c = chat([("search_restaurants", {"cuisine": ["Chinese", "Biryani"]})], "One cuisine, please?")
    assert c.say("Chinese or biryani").text == "One cuisine, please?"
    assert "cuisine" in c.errors[0]


def test_an_empty_reply_is_an_error(chat, sql):
    c = chat("")
    with pytest.raises(AppError, match="no answer"):
        c.say("hi")
    assert saved_history(sql, c) == []


def test_a_reply_cannot_take_forever(chat, monkeypatch):
    class Slow(ScriptedModel):
        async def stream(self, *args):
            await asyncio.sleep(30)
            yield "never"

    monkeypatch.setattr(get_settings(), "turn_seconds", 0.2)
    c = chat()
    c.model = Slow()
    with pytest.raises(AppError, match="too long"):
        c.say("hi")


def test_a_chat_belongs_to_one_user(chat):
    mine, other = chat("hello"), chat("hello")
    other.id = mine.id
    with pytest.raises(AppError, match="not found"):
        other.say("hi")


def test_agent_tokens_are_removed(chat, sql):
    c = chat("hello")
    c.say("hi")
    assert sql("select 1 from access_tokens where user_id = :u", u=c.user_id) == []


AGREES = """
yes | Yes, place the order | Yes, confirm the large order | yesss | ok | okay, do it | sure
place the order | please order | let's do it | great, order it | looks good | 👍
please go ahead | no problem, go ahead
yes, no onions | yes please | looks good to me | theek hai kar do | order kar dijiye
Haan kar do | ha | ji haan | haan ji | theek hai | kar do
हाँ | जी हाँ | ठीक है | कर दो
"""
DOES_NOT_AGREE = """
I'm fine, thanks | I'm good | ok, no thanks | yes, no thanks | yes, is it spicy?
no | nope | not now | not sure | I'm not sure | not okay | no, that's ok | I never said yes
can't confirm yet | won't confirm | can you confirm the price | confirm the price first
wait | later | leave it | never mind | hmm | too expensive | ok let me think | one minute
I will confirm in the evening | yes please save it | yes tomorrow | order it at 8 | yes 2
yes, no nuts | yes, I'm allergic to nuts | yes the paneer one | yes to my office | yes it's wrong
yes confirm cancellation | don't worry, I'll cook | no problem, next time | yeah right | yes ❌
haan kal | haan do | haan ek minute | haan galat hai | haan band karo | हाँ कल | हाँ बंद करो
yes but make it two | yes, add a coke | yes if it is not spicy | ok show me pizza | ok 2
ok but is it spicy? | show me something good | great, what else do you have
ji nahi | nahi ji | na ji | haan nahi | bilkul nahi | nahi, theek hai rehne do | nhi
mat karo | ruko | cancel kar do | baad mein | kuch aur dikhao | kitna hua
नहीं | जी नहीं | बिल्कुल नहीं | मत करो | रुको | रद्द करो | रहने दो | कितना हुआ
"""


def phrases(text):
    return [p.strip() for line in text.strip().splitlines() for p in line.split("|")]


@pytest.mark.parametrize("text", phrases(AGREES))
def test_agreement_is_recognised(text):
    assert not refuses_consent(text)


@pytest.mark.parametrize("text", phrases(DOES_NOT_AGREE))
def test_anything_else_is_not_agreement(text):
    assert refuses_consent(text)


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


def test_chat_history_is_private(app, base_url):
    first, second = (account(base_url, f"private{i}@example.com") for i in (1, 2))
    app.state.model = ScriptedModel("Hello.")
    first.post("/chat", json={"message": "only for me"})
    assert len(first.get("/chat").json()["messages"]) == 2
    assert second.get("/chat").json() == {"conversation_id": None, "messages": []}


def test_errors_reach_the_browser(app, web):
    app.state.model = ScriptedModel(BUSY)
    last = read_events(web.post("/chat", json={"message": "hi"}))[-1]
    assert last == {"type": "error", "code": "GENIE_BUSY", "message": BUSY.message}


def test_one_reply_at_a_time(app, web):
    class Slow(ScriptedModel):
        async def stream(self, *args):
            await asyncio.sleep(1)
            async for piece in super().stream(*args):
                yield piece

    app.state.model = Slow("first", "second")
    with ThreadPoolExecutor() as pool:
        first = pool.submit(web.post, "/chat", json={"message": "hi"})
        time.sleep(0.4)
        refused = web.post("/chat", json={"message": "again"})
    assert refused.json()["error"]["code"] == "GENIE_REPLYING"
    assert read_events(first.result())[-1]["type"] == "done"


def test_daily_limit_of_messages(app, web, monkeypatch):
    app.state.model = ScriptedModel("Hello.", "Hello.")
    monkeypatch.setattr(chat_api, "user_day_limit", RateLimit(1, 60, "All used for today."))
    assert web.post("/chat", json={"message": "hi"}).status_code == 200
    refused = web.post("/chat", json={"message": "hi"})
    assert refused.status_code == 429 and "All used" in refused.json()["error"]["message"]


def test_button_texts_are_the_same_in_the_web_app_and_here():
    page = (get_settings().web_dir.parent / "src" / "Chat.tsx").read_text("utf-8").lower()
    assert all(f'"{text}"' in page for text in BUTTONS)


@pytest.mark.parametrize("message", ["", "   ", "a\x00b", "x" * 1001])
def test_unusable_messages_are_refused_before_the_model_starts(web, message):
    assert web.post("/chat", json={"message": message}).status_code == 422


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
    ("message", "earlier", "expected"),
    [
        ("make it two", [], "English"),
        ("kuch teekha khana chahiye", [], "Hinglish"),
        ("मुझे डोसा चाहिए", [], "Hindi"),
        ("I want veg chow mein under 250", [], "English"),
        ("ek masala dosa bhejo", [], "Hinglish"),
        # A short message does not change the language of the chat.
        ("make it two", ["kuch teekha chahiye"], "Hinglish"),
        ("ok", ["make it two", "मुझे डोसा चाहिए"], "Hindi"),
        ("ok", ["one masala dosa for me please", "kuch teekha chahiye"], "English"),
        ("Yes, confirm the large order", ["das dosa chahiye"], "Hinglish"),  # sent by a button
        ("please show me something else instead", ["kuch teekha chahiye"], "English"),
    ],
)
def test_reply_language(message, earlier, expected):
    assert reply_language(message, earlier).startswith(expected)


def test_the_language_of_the_chat_is_remembered(chat, sql):
    c = chat("Zaroor!", "Theek hai!")
    c.say("kuch teekha chahiye")
    c.say("make it two")
    contexts = [m["text"] for m in saved_history(sql, c) if m["role"] == "user"]
    assert "Reply in: Hinglish" in contexts[1]
