"""Anthropic implementation of ModelClient, via the official `anthropic` SDK.

Never construct this directly — go through `llm.build_client()`, which wraps it
so redaction cannot be skipped (see `llm/base.py`).

Notes on the choices here, since they are not obvious from the call sites:

- **Adaptive thinking is on.** Diagnosis is a reasoning task; depth is controlled
  with `output_config.effort` rather than a token budget (`budget_tokens` is
  removed on this model family and returns a 400).
- **Refusal fallbacks are enabled on `generate`.** Log content occasionally trips
  safety classifiers; without a fallback a declined request simply stops. This
  uses the beta messages endpoint. `generate_structured` uses the non-beta
  `messages.parse()` helper and therefore does *not* carry a fallback — callers
  must check `Completion.refused` / handle a raised parse failure.
- **No retry logic.** Retries, timeouts and backoff belong to the agent layer
  (architecture.md §5.5: determinism lives in code, and that code is one layer
  up). The SDK's own retry of 429/5xx stays enabled.

Not verified against the live API in this environment — there is no key here, so
the request shapes come from the SDK reference, not from an observed 200.
"""

from __future__ import annotations

import time
from typing import Any, TypeVar

from pydantic import BaseModel

from llm.base import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    Completion,
    Effort,
    Message,
    Usage,
)

T = TypeVar("T", bound=BaseModel)

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicClient:
    """Thin adapter. Holds no diagnostic logic — that lives in `agent/`."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        client: Any | None = None,
        enable_fallbacks: bool = True,
    ) -> None:
        if client is None:
            import anthropic  # imported lazily so tests need no SDK installed

            client = anthropic.AsyncAnthropic()
        self._client = client
        self._model = model
        self._enable_fallbacks = enable_fallbacks

    @staticmethod
    def _wire(messages: list[Message]) -> list[dict[str, str]]:
        return [{"role": m.role, "content": m.content} for m in messages]

    @staticmethod
    def _usage(raw: Any) -> Usage:
        usage = getattr(raw, "usage", None)
        if usage is None:
            return Usage()
        return Usage(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        )

    async def generate(
        self,
        messages: list[Message],
        *,
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        effort: Effort = "high",
    ) -> Completion:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": self._wire(messages),
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort},
        }
        if system is not None:
            kwargs["system"] = system

        started = time.perf_counter()
        if self._enable_fallbacks:
            response = await self._client.beta.messages.create(
                betas=[_FALLBACK_BETA], fallbacks="default", **kwargs
            )
        else:
            response = await self._client.messages.create(**kwargs)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        text = "".join(
            block.text
            for block in response.content
            if getattr(block, "type", None) == "text"
        )
        return Completion(
            text=text,
            model=getattr(response, "model", self._model),
            usage=self._usage(response),
            stop_reason=getattr(response, "stop_reason", None),
            latency_ms=elapsed_ms,
            request_id=getattr(response, "_request_id", None),
        )

    async def generate_structured(
        self,
        messages: list[Message],
        schema: type[T],
        *,
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        effort: Effort = "high",
    ) -> T:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": self._wire(messages),
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort},
            "output_format": schema,
        }
        if system is not None:
            kwargs["system"] = system

        response = await self._client.messages.parse(**kwargs)
        parsed = response.parsed_output
        if parsed is None:
            raise ValueError(
                f"model returned no parsable {schema.__name__} "
                f"(stop_reason={getattr(response, 'stop_reason', None)})"
            )
        return parsed
