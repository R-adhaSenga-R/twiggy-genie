"""Both provider adapters, checked against canned responses (no network)."""

import asyncio
import base64
import json

import anthropic
import httpx2
import pytest
from google import genai
from google.genai import types as g

from app.agent.models import ClaudeModel, GeminiModel, ToolOutput, ToolSpec, Usage, cost_usd
from app.errors import AppError

TOOLS = [ToolSpec("view_cart", "Show the cart", {"type": "object", "properties": {}})]


def transport(body: str, seen: list):
    def handle(request):
        seen.append(json.loads(request.content))
        return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})

    return httpx2.MockTransport(handle)


def collect(model, history):
    async def run():
        return [x async for x in model.stream("system", history, TOOLS)]

    return asyncio.run(run())


def claude(body, seen):
    model = ClaudeModel("claude-haiku-5-5", "test")
    model._client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx2.AsyncClient(transport=transport(body, seen))
    )
    return model


def claude_body(stop="tool_use"):
    events = [
        {"type": "message_start", "message": {
            "id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 5, "cache_read_input_tokens": 7,
                      "cache_creation_input_tokens": 3, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0,
         "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0,
         "delta": {"type": "signature_delta", "signature": "c2ln"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1,
         "delta": {"type": "text_delta", "text": "Looking"}},
        {"type": "content_block_stop", "index": 1},
        {"type": "content_block_start", "index": 2, "content_block": {
            "type": "tool_use", "id": "t1", "name": "view_cart", "input": {}}},
        {"type": "content_block_stop", "index": 2},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
         "usage": {"output_tokens": 9}},
        {"type": "message_stop"},
    ]  # fmt: skip
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def test_claude_round_trip_keeps_thinking():
    seen = []
    model = claude(claude_body(), seen)
    history = [model.user_message("hi")]
    text, reply = collect(model, history)
    assert text == reply.text == "Looking"
    assert reply.calls[0].id == "t1"
    assert reply.usage == Usage(input=5, cache_read=7, cache_write=3, output=9)
    history += [reply.message, model.tool_message([ToolOutput(reply.calls[0], "{}")])]
    history = json.loads(json.dumps(history))  # as stored in the database
    collect(model, history)
    sent = seen[1]["messages"]
    assert sent[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "c2ln"}
    assert sent[2]["content"][0]["tool_use_id"] == "t1"


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_claude_never_returns_calls_from_a_cut_off_reply(stop):
    with pytest.raises(AppError, match="could not finish"):
        collect(claude(claude_body(stop), []), [{"role": "user", "content": "hi"}])


@pytest.mark.parametrize("error", ["overloaded_error", "api_error"])
def test_claude_overload_in_the_middle_of_a_reply_means_busy(error):
    event = {"type": "error", "error": {"type": error, "message": "x"}}
    start = claude_body().split("event: content_block_stop")[0]
    body = f"{start}event: error\ndata: {json.dumps(event)}\n\n"
    with pytest.raises(AppError) as caught:
        collect(claude(body, []), [{"role": "user", "content": "hi"}])
    assert caught.value.code == "GENIE_BUSY"


@pytest.mark.parametrize("error", [httpx2.ReadTimeout, httpx2.ConnectError, httpx2.ReadError])
def test_gemini_network_trouble_means_busy(error):
    def fail(request):
        raise error("no answer", request=request)

    model = GeminiModel("gemini-3.8-flash", "test")
    model._client = genai.Client(
        api_key="test",
        http_options=g.HttpOptions(async_client_args={"transport": httpx2.MockTransport(fail)}),
    )
    with pytest.raises(AppError) as caught:
        collect(model, [model.user_message("hi")])
    assert caught.value.code == "GENIE_BUSY"


def test_a_used_up_quota_means_busy():
    def refuse(request):
        error = {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}
        return httpx2.Response(429, json={"type": "error", "error": error})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(refuse))
    claude_model, gemini_model = ClaudeModel("m", "test"), GeminiModel("m", "test")
    claude_model._client = anthropic.AsyncAnthropic(
        api_key="test", max_retries=0, http_client=client
    )
    gemini_model._client = genai.Client(
        api_key="test",
        http_options=g.HttpOptions(async_client_args={"transport": httpx2.MockTransport(refuse)}),
    )
    for model in (claude_model, gemini_model):
        with pytest.raises(AppError) as caught:
            collect(model, [model.user_message("hi")])
        assert caught.value.code == "GENIE_BUSY"


def test_replies_written_by_code_fit_each_history():
    claude_model, gemini_model = ClaudeModel("m", "test"), GeminiModel("m", "test")
    assert claude_model.assistant_message("Done")["role"] == "assistant"
    assert gemini_model.assistant_message("Done") == {"role": "model", "parts": [{"text": "Done"}]}


def test_gemini_round_trip_keeps_signatures():
    seen = []
    signature = base64.b64encode(b"\x00\xffsig").decode()
    chunks = [
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Looking"}]}}]},
        {
            "candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
                {"functionCall": {"id": "f1", "name": "view_cart", "args": {}},
                 "thoughtSignature": signature}]}}],
            "usageMetadata": {"promptTokenCount": 20, "cachedContentTokenCount": 5,
                              "candidatesTokenCount": 4, "thoughtsTokenCount": 3},
        },
    ]  # fmt: skip
    body = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks)
    model = GeminiModel("gemini-3.8-flash", "test")
    model._client = genai.Client(
        api_key="test",
        http_options=g.HttpOptions(async_client_args={"transport": transport(body, seen)}),
    )
    history = [model.user_message("hi")]
    text, reply = collect(model, history)
    assert text == reply.text == "Looking"
    assert reply.calls[0].name == "view_cart"
    assert reply.usage == Usage(input=15, cache_read=5, output=7)
    history += [reply.message, model.tool_message([ToolOutput(reply.calls[0], "{}")])]
    collect(model, json.loads(json.dumps(history)))
    part = seen[1]["contents"][1]["parts"][1]
    assert base64.urlsafe_b64decode(part["thoughtSignature"].replace("+", "-").replace("/", "_"))
    assert part["functionCall"]["name"] == "view_cart"
    assert seen[1]["contents"][2]["parts"][0]["functionResponse"]["id"] == "f1"


def test_cost():
    usage = Usage(input=1_000_000, output=1_000_000)
    assert cost_usd("claude-haiku-5-5", usage) == pytest.approx(0.60)
    assert cost_usd("unknown", usage) is None
