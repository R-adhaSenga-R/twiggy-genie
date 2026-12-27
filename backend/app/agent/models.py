"""One small interface over the two model providers.

History is kept in each provider's own format and is only ever added to, because both providers
return signed reasoning blocks that must be sent back unchanged.
"""

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic
import httpx2
from google import genai
from google.genai import errors as gemini_errors
from google.genai import types as g

from app.config import Settings
from app.errors import AppError

log = logging.getLogger("twiggy.agent")
MAX_OUTPUT_TOKENS = 8000


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class ToolOutput:
    call: ToolCall
    text: str
    is_error: bool = False


@dataclass
class Usage:
    input: int = 0  # not from cache
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0

    def add(self, other: "Usage") -> None:
        self.input += other.input
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write
        self.output += other.output


@dataclass
class Reply:
    """The end of one model response. `message` goes back into the history as it is."""

    message: dict[str, Any]
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


class ChatModel(Protocol):
    provider: str
    name: str

    def user_message(self, text: str) -> dict[str, Any]: ...

    def assistant_message(self, text: str) -> dict[str, Any]:
        """A reply written by our own code, for when the model cannot finish one."""
        ...

    def tool_message(self, outputs: list[ToolOutput]) -> dict[str, Any]: ...

    def stream(
        self, system: str, history: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> AsyncIterator[str | Reply]:
        """Yield pieces of text, then one Reply."""
        ...


def _busy(exc: Exception) -> AppError:
    log.warning("model call failed: %s %s", type(exc).__name__, str(exc)[:200])
    return AppError("GENIE_BUSY", "Genie is busy right now. Please try again in a minute.", 503)


# An error in the middle of a stream arrives with status 200, so only its type tells what it is.
_TEMPORARY = ("overloaded_error", "rate_limit_error", "api_error", "timeout_error")


class ClaudeModel:
    provider = "anthropic"

    def __init__(self, name: str, api_key: str) -> None:
        self.name = name
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=40, max_retries=1)

    def user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": [{"type": "text", "text": text}]}

    def assistant_message(self, text: str) -> dict[str, Any]:
        return {"role": "assistant", "content": [{"type": "text", "text": text}]}

    def tool_message(self, outputs: list[ToolOutput]) -> dict[str, Any]:
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": o.call.id,
                    "content": o.text,
                    "is_error": o.is_error,
                }
                for o in outputs
            ],
        }

    async def stream(
        self, system: str, history: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> AsyncIterator[str | Reply]:
        try:
            async with self._client.messages.stream(
                model=self.name,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=history,
                tools=[
                    {"name": t.name, "description": t.description, "input_schema": t.schema}
                    for t in tools
                ],
                output_config={"effort": "low"},
                cache_control={"type": "ephemeral"},
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except anthropic.APIConnectionError as exc:
            raise _busy(exc) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code == 429 or exc.status_code >= 500 or exc.type in _TEMPORARY:
                raise _busy(exc) from exc
            raise

        if final.stop_reason not in ("end_turn", "tool_use"):
            # A cut-off or refused response can hold incomplete tool calls, so run none of them.
            log.warning("model stopped early: %s", final.stop_reason)
            raise AppError("GENIE_STOPPED", "Genie could not finish that reply. Try again.", 502)
        yield Reply(
            message={
                "role": "assistant",
                "content": [b.model_dump(mode="json", exclude_none=True) for b in final.content],
            },
            text="".join(b.text for b in final.content if b.type == "text"),
            calls=[
                ToolCall(id=b.id, name=b.name, args=dict(b.input))
                for b in final.content
                if b.type == "tool_use"
            ],
            usage=Usage(
                input=final.usage.input_tokens,
                cache_read=final.usage.cache_read_input_tokens or 0,
                cache_write=final.usage.cache_creation_input_tokens or 0,
                output=final.usage.output_tokens,
            ),
        )


class GeminiModel:
    provider = "gemini"

    def __init__(self, name: str, api_key: str) -> None:
        self.name = name
        # The SDK's default of five attempts can keep a user waiting for minutes.
        options = g.HttpOptions(timeout=40_000, retry_options=g.HttpRetryOptions(attempts=2))
        self._client = genai.Client(api_key=api_key, http_options=options)

    @staticmethod
    def _dump(content: g.Content) -> dict[str, Any]:
        return content.model_dump(mode="json", exclude_none=True)

    def user_message(self, text: str) -> dict[str, Any]:
        return self._dump(g.Content(role="user", parts=[g.Part(text=text)]))

    def assistant_message(self, text: str) -> dict[str, Any]:
        return self._dump(g.Content(role="model", parts=[g.Part(text=text)]))

    def tool_message(self, outputs: list[ToolOutput]) -> dict[str, Any]:
        parts = [
            g.Part(
                function_response=g.FunctionResponse(
                    id=o.call.id or None,
                    name=o.call.name,
                    response={"error" if o.is_error else "result": o.text},
                )
            )
            for o in outputs
        ]
        return self._dump(g.Content(role="user", parts=parts))

    async def stream(
        self, system: str, history: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> AsyncIterator[str | Reply]:
        config = g.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            tools=[
                g.Tool(
                    function_declarations=[
                        g.FunctionDeclaration(
                            name=t.name, description=t.description, parameters_json_schema=t.schema
                        )
                        for t in tools
                    ]
                )
            ],
            automatic_function_calling=g.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=g.ThinkingConfig(thinking_level=g.ThinkingLevel.LOW),
        )
        # Reading from JSON turns the base64 signatures back into bytes.
        contents = [g.Content.model_validate_json(json.dumps(m)) for m in history]
        parts: list[g.Part] = []
        usage = Usage()
        finish = None
        try:
            async for chunk in await self._client.aio.models.generate_content_stream(
                model=self.name, contents=contents, config=config
            ):
                if chunk.usage_metadata:
                    u = chunk.usage_metadata
                    cached = u.cached_content_token_count or 0
                    usage = Usage(
                        input=(u.prompt_token_count or 0) - cached,
                        cache_read=cached,
                        output=(u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
                    )
                for candidate in chunk.candidates or []:
                    finish = candidate.finish_reason or finish
                    for part in (candidate.content.parts if candidate.content else None) or []:
                        parts.append(part)
                        if part.text and not part.thought:
                            yield part.text
        except httpx2.TransportError as exc:  # a timeout or a lost connection
            raise _busy(exc) from exc
        except gemini_errors.APIError as exc:
            if exc.code == 429 or exc.code >= 500:
                raise _busy(exc) from exc
            raise

        if finish != g.FinishReason.STOP or not parts:
            log.warning("model stopped early: %s", finish)
            raise AppError("GENIE_STOPPED", "Genie could not finish that reply. Try again.", 502)
        yield Reply(
            message=self._dump(g.Content(role="model", parts=parts)),
            text="".join(p.text for p in parts if p.text and not p.thought),
            calls=[
                ToolCall(
                    id=p.function_call.id or "",
                    name=p.function_call.name,
                    args=dict(p.function_call.args or {}),
                )
                for p in parts
                if p.function_call
            ],
            usage=usage,
        )


# US dollars per million tokens: (input, cache read, cache write, output).
# Checked on 2026-12-25. Google doubles the gemini-3.8-flash price on 2027-01-01.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.01, 0.125, 0.50),
    "claude-sonnet-5-6": (2.00, 0.10, 2.50, 10.00),
    "gemini-3.8-flash": (0.75, 0.075, 0.0, 3.75),
    "gemini-3.5-flash-lite": (0.30, 0.03, 0.0, 2.50),
    "gemini-3.1-flash-lite": (0.25, 0.025, 0.0, 1.50),
}


def cost_usd(model: str, usage: Usage) -> float | None:
    """List price of the tokens used, even if they were free. None if the price is unknown."""
    if model not in PRICES:
        return None
    counts = (usage.input, usage.cache_read, usage.cache_write, usage.output)
    return sum(n * p for n, p in zip(counts, PRICES[model], strict=True)) / 1_000_000


def build_model(settings: Settings) -> ChatModel:
    if settings.llm_provider == "anthropic" and settings.anthropic_api_key:
        return ClaudeModel(settings.anthropic_model, settings.anthropic_api_key)
    if settings.llm_provider == "gemini" and settings.gemini_api_key:
        return GeminiModel(settings.gemini_model, settings.gemini_api_key)
    raise AppError("GENIE_NOT_SET_UP", "Genie has no model key yet. See the README.", 503)
