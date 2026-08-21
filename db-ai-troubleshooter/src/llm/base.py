"""Provider-agnostic model client. See docs/architecture.md §5.1 (decision D6).

The interface is ours; each implementation uses its provider's own SDK. That is
what keeps the Month-7 vLLM swap a config change instead of a rewrite.

**Redaction is part of the client, not a step someone remembers to call.**
`build_client()` returns a `RedactingClient` wrapper, and it is the only
supported way to construct one. security-design.md §5 says no unsanitized
content may leave the machine; a convention that a caller must remember is not
that guarantee, so the guarantee lives in the call path itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from core.redaction import Redactor

T = TypeVar("T", bound=BaseModel)

Effort = Literal["low", "medium", "high", "xhigh", "max"]

#: Every model call in this project goes through here, so the default lives here.
DEFAULT_MODEL = "claude-opus-5"
DEFAULT_MAX_TOKENS = 16000


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class Completion:
    """One model response, plus what the run record needs to account for it."""

    text: str
    model: str
    usage: Usage = field(default_factory=Usage)
    stop_reason: str | None = None
    latency_ms: int = 0
    request_id: str | None = None

    @property
    def refused(self) -> bool:
        """Safety classifiers declined. Callers must check before reading text."""
        return self.stop_reason == "refusal"


@runtime_checkable
class ModelClient(Protocol):
    """What the rest of the system is allowed to know about a model."""

    async def generate(
        self,
        messages: list[Message],
        *,
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        effort: Effort = "high",
    ) -> Completion: ...

    async def generate_structured(
        self,
        messages: list[Message],
        schema: type[T],
        *,
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        effort: Effort = "high",
    ) -> T: ...


class RedactingClient:
    """Wraps a ModelClient so nothing reaches the provider un-redacted.

    Not a convenience. This is the enforcement point for security-design.md §5:
    the redactor runs on every message and on the system prompt, and if it raises,
    the call raises too — the request is never made.
    """

    def __init__(self, inner: ModelClient, redactor: Redactor) -> None:
        self._inner = inner
        self._redactor = redactor

    @property
    def redactor(self) -> Redactor:
        """Exposed so the run record can persist the (local-only) mapping."""
        return self._redactor

    def _clean(
        self, messages: list[Message], system: str | None
    ) -> tuple[list[Message], str | None]:
        # A RedactionError here propagates on purpose: fail closed.
        cleaned = [Message(m.role, self._redactor.redact(m.content)) for m in messages]
        return cleaned, self._redactor.redact(system) if system is not None else None

    async def generate(
        self,
        messages: list[Message],
        *,
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        effort: Effort = "high",
    ) -> Completion:
        messages, system = self._clean(messages, system)
        return await self._inner.generate(
            messages, system=system, max_tokens=max_tokens, effort=effort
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
        messages, system = self._clean(messages, system)
        return await self._inner.generate_structured(
            messages, schema, system=system, max_tokens=max_tokens, effort=effort
        )


def build_client(
    inner: ModelClient, *, redactor: Redactor | None = None, **_: Any
) -> RedactingClient:
    """The only supported way to get a client. Always wrapped."""
    return RedactingClient(inner, redactor or Redactor())
