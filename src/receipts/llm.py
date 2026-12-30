"""The only place that calls a model. It has no tools, and its answer always has a fixed shape."""

from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from typing import Any, Literal

import anthropic
from openinference.semconv.trace import SpanAttributes
from pydantic import BaseModel, ValidationError

from receipts import ledger, trace

type Effort = Literal["low", "medium", "high"]


class ModelError(RuntimeError):
    """The model did not give what was asked for."""


class NoAnswer(ModelError):
    """It answered, and the answer cannot be used: it refused, or it was too long. Another try can differ."""


class Unreachable(ModelError):
    """No key, no network, or the service failed. It says nothing about the script."""


class NoCredit(ModelError):
    """The account of the key has no money left, or reached its own limit."""


def _failed(error: Exception) -> ModelError:
    said = str(getattr(error, "message", "")).lower()
    if "credit balance" in said or "usage limit" in said:
        return NoCredit("the key has no credit left, or reached its limit in the Console")
    return Unreachable(f"the model did not answer: {type(error).__name__}")


@dataclass(frozen=True)
class Answer[T: BaseModel]:
    value: T
    cost: Decimal
    tokens: ledger.Tokens


@cache
def _client() -> anthropic.Anthropic:
    try:
        # Its own traces would count each call twice, and save the ids of the account.
        return anthropic.Anthropic(timeout=180.0, open_telemetry=False)
    except anthropic.AnthropicError:
        raise Unreachable("set ANTHROPIC_API_KEY to write or check a script") from None


def ask[T: BaseModel](
    purpose: str,
    shape: type[T],
    system: str,
    message: str,
    *,
    model: str = ledger.OPUS,
    effort: Effort = "medium",
    max_tokens: int = 8000,
    shared: str | None = None,
) -> Answer[T]:
    """`shared` is a long text that many questions repeat, so it goes first and is cached."""
    prompt: list[Any] = [{"type": "text", "text": system}]
    if shared is not None:
        prompt.append({"type": "text", "text": shared, "cache_control": {"type": "ephemeral"}})
    messages: list[Any] = [{"role": "user", "content": message}]
    values = {
        SpanAttributes.LLM_MODEL_NAME: model,
        SpanAttributes.INPUT_VALUE: message,
        SpanAttributes.LLM_INVOCATION_PARAMETERS: {"effort": effort, "max_tokens": max_tokens},
    }
    with trace.step(purpose, "LLM", **values) as span:
        client = _client()
        try:
            counted = client.messages.count_tokens(
                model=model, system=prompt, messages=messages, output_format=shape
            ).input_tokens
        except anthropic.APIError as error:
            raise _failed(error) from None
        entry = ledger.reserve(purpose, model, counted, max_tokens)
        try:
            with client.messages.stream(
                model=model,
                max_tokens=max_tokens,
                system=prompt,
                messages=messages,
                output_config={"effort": effort},
                output_format=shape,
            ) as stream:
                reply = stream.get_final_message()
        except anthropic.BadRequestError as error:
            ledger.settle(entry, model, ledger.Tokens())  # refused before it ran, so it has no cost
            raise _failed(error) from None
        # From here the call may have been billed. With no answer, nobody settles it, and its worst case
        # stays as spent. That is also what happens if this program is closed in the middle.
        except anthropic.APIError as error:
            raise _failed(error) from None
        except (ValidationError, ValueError) as error:
            raise NoAnswer(f"the answer was cut or has another shape: {type(error).__name__}") from None
        tokens = ledger.Tokens(
            read=reply.usage.input_tokens,
            write=reply.usage.output_tokens,
            cache_write=reply.usage.cache_creation_input_tokens or 0,
            cache_read=reply.usage.cache_read_input_tokens or 0,
        )
        spent = ledger.settle(entry, model, tokens)
        trace.put(
            span,
            {
                SpanAttributes.LLM_TOKEN_COUNT_PROMPT: tokens.prompt,
                SpanAttributes.LLM_TOKEN_COUNT_COMPLETION: tokens.write,
                SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ: tokens.cache_read,
                SpanAttributes.LLM_COST_TOTAL: float(spent),
                "receipts.stop_reason": reply.stop_reason,
            },
        )
        if reply.stop_reason != "end_turn" or reply.parsed_output is None:
            raise NoAnswer(f"no usable answer: {reply.stop_reason}")
        trace.put(span, {SpanAttributes.OUTPUT_VALUE: reply.parsed_output.model_dump_json()})
        return Answer(reply.parsed_output, spent, tokens)
