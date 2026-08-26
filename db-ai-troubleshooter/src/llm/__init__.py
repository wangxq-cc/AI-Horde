"""Provider-agnostic model client (generate / generate_structured).

Always construct through `build_client()` — it wraps the provider in the
redacting guard, which is what makes security-design.md §5 enforceable rather
than merely documented.
"""

from llm.base import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    Completion,
    Effort,
    Message,
    ModelClient,
    RedactingClient,
    Usage,
    build_client,
)

__all__ = [
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MODEL",
    "Completion",
    "Effort",
    "Message",
    "ModelClient",
    "RedactingClient",
    "Usage",
    "build_client",
]
