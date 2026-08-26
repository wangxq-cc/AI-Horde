"""Makes the dependency rule in docs/architecture.md §3 fail loudly.

The one that matters most: **`tools/` may never import `llm/`.**

A tool that asks a model something is a tool whose behavior can be steered by
whatever text got into its input — and its input is untrusted log content. Keeping
the executing layer model-free is what makes "a successful prompt injection can at
most waste read-only tool calls" true by construction rather than by hope.

The others are ordinary layering hygiene: MCP servers are thin adapters over the
tool layer, and the model client has no internal dependencies so the Month-7 vLLM
swap stays a config change.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"

# layer -> layers it must not depend on
FORBIDDEN: dict[str, set[str]] = {
    "tools": {"llm", "agent", "api", "retrieval"},
    "mcp": {"llm", "agent", "api"},
    "llm": {"core_only"},  # handled specially below
    "core": {"llm", "ingest", "retrieval", "tools", "agent", "mcp", "api"},
}

LAYERS = {"core", "llm", "ingest", "retrieval", "tools", "agent", "mcp", "api"}


def _imported_layers(path: Path) -> set[str]:
    """Top-level project layers imported by one module, in either
    `from core.types import X` or `from src.core.types import X` form."""
    found: set[str] = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import — stays inside its own layer
                continue
            names = [node.module or ""]
        for name in names:
            parts = name.split(".")
            head = parts[1] if parts[:1] == ["src"] and len(parts) > 1 else parts[0]
            if head in LAYERS:
                found.add(head)
    return found


def _modules(layer: str) -> list[Path]:
    return sorted((SRC / layer).rglob("*.py"))


@pytest.mark.parametrize("layer", sorted(LAYERS))
def test_layer_exists(layer: str) -> None:
    assert (SRC / layer / "__init__.py").is_file(), f"missing package src/{layer}"


def test_tools_never_import_llm() -> None:
    """The load-bearing one. Called out separately so a failure names the reason."""
    offenders = [m for m in _modules("tools") if "llm" in _imported_layers(m)]
    assert not offenders, (
        "src/tools must never import src/llm — the executing layer has to stay "
        f"un-steerable by injected text. Offending modules: {offenders}"
    )


@pytest.mark.parametrize("layer", ["tools", "mcp", "core"])
def test_forbidden_dependencies(layer: str) -> None:
    banned = FORBIDDEN[layer]
    violations: list[tuple[Path, str]] = []
    for module in _modules(layer):
        for dep in _imported_layers(module) & banned:
            violations.append((module, dep))
    assert not violations, f"src/{layer} must not depend on {sorted(banned)}: {violations}"


def test_llm_has_no_internal_dependencies() -> None:
    """Keeps the provider-agnostic client swappable (decision D6)."""
    violations = [
        (m, sorted(_imported_layers(m) - {"llm", "core"})) for m in _modules("llm")
    ]
    violations = [(m, deps) for m, deps in violations if deps]
    assert not violations, f"src/llm may only depend on src/core: {violations}"
