"""Deterministic client for tests and offline eval runs.

architecture.md §5.1: no unit test or eval may hit a live model. This is what
they use instead.

It also records exactly what it was handed, which is what makes the redaction
guarantee testable — a test can seed secrets in the input and then assert on
`received_messages` that nothing sensitive got as far as "the provider".
"""

from __future__ import annotations

import json
from typing import TypeVar

from pydantic import BaseModel

from llm.base import Completion, Effort, Message, Usage

T = TypeVar("T", bound=BaseModel)


class FakeClient:
    """Returns scripted responses; remembers everything it was given."""

    def __init__(
        self,
        *,
        responses: list[str] | None = None,
        structured: list[BaseModel] | None = None,
        model: str = "fake-model",
    ) -> None:
        self._responses = list(responses or [])
        self._structured = list(structured or [])
        self._model = model
        self.received_messages: list[list[Message]] = []
        self.received_systems: list[str | None] = []
        self.calls = 0

    # -- inspection ------------------------------------------------------- #

    @property
    def last_payload(self) -> str:
        """Everything the client was handed on the last call, as one string.

        Convenient for `assert secret not in client.last_payload`.
        """
        if not self.received_messages:
            return ""
        parts = [m.content for m in self.received_messages[-1]]
        if self.received_systems and self.received_systems[-1]:
            parts.append(self.received_systems[-1] or "")
        return "\n".join(parts)

    @property
    def all_payloads(self) -> str:
        chunks: list[str] = []
        for batch in self.received_messages:
            chunks.extend(m.content for m in batch)
        chunks.extend(s for s in self.received_systems if s)
        return "\n".join(chunks)

    # -- ModelClient ------------------------------------------------------ #

    def _record(self, messages: list[Message], system: str | None) -> None:
        self.received_messages.append(list(messages))
        self.received_systems.append(system)
        self.calls += 1

    async def generate(
        self,
        messages: list[Message],
        *,
        system: str | None = None,
        max_tokens: int = 16000,
        effort: Effort = "high",
    ) -> Completion:
        self._record(messages, system)
        text = self._responses.pop(0) if self._responses else ""
        return Completion(
            text=text,
            model=self._model,
            usage=Usage(input_tokens=0, output_tokens=0),
            stop_reason="end_turn",
        )

    async def generate_structured(
        self,
        messages: list[Message],
        schema: type[T],
        *,
        system: str | None = None,
        max_tokens: int = 16000,
        effort: Effort = "high",
    ) -> T:
        self._record(messages, system)
        if self._structured:
            value = self._structured.pop(0)
            if not isinstance(value, schema):
                raise TypeError(
                    f"scripted response is {type(value).__name__}, expected {schema.__name__}"
                )
            return value
        if self._responses:
            return schema.model_validate(json.loads(self._responses.pop(0)))
        raise RuntimeError(
            f"FakeClient has no scripted response for {schema.__name__}; "
            "pass responses= or structured= when constructing it"
        )
