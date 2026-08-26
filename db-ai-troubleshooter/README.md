# db-ai-troubleshooter

A **Database / Backup Troubleshooting Agent** — the single real project that a 12-month
transition from *C++ / Linux / database / backup-recovery engineer* to
*Distributed Database & AI Systems Engineer* is built around.

It takes a failure (backup/restore log, config, cluster state), retrieves similar past
cases, calls read-only diagnostic tools, and returns a **ranked, evidence-linked root
cause** plus a recommendation — never executing destructive actions on its own.

## Current phase

**Phase 0 — harvesting real cases and reverse-engineering the tool spec.**

The core loop, run once per real ticket at work:

1. Treat Claude Code as the diagnostic agent. Paste the (sanitized) log; ask for
   component + severity + ranked causes tied to evidence, **plus the list of tools it
   wished it had**. That list is the `src/tools/` build order, derived from reality.
2. Capture the case as `data/sanitized/case_NNN.md` per `docs/case-template.md`, with
   the Labels section filled so it doubles as an eval item.

~20–30 cases produce the RAG corpus, the agent test set, and the evaluation benchmark
simultaneously — which is why the template has a Labels section.

## Running it

```bash
uv venv .venv && uv pip install -p .venv -e ".[dev]"
.venv/bin/python -m pytest -q
PYTHONPATH=src .venv/bin/python analyze.py backup.log --db yashandb --version 23.x
```

`analyze.py` is a stub: the deterministic log parser behind it is the Week-2
exercise and gets written by hand. What already holds is the contract — its output
validates against `core.types.Diagnosis`, so the parser has a fixed target to hit.

Redaction is not a step a caller remembers — `llm.build_client()` is the only
supported constructor and it always returns a wrapper that sanitizes every message
and system prompt before the request leaves. If sanitizing raises, the request is
never made. `tests/test_llm_guard.py` seeds a log with a password, an internal
hostname, an IP, a customer name and a path, and asserts none of them reach the
provider — while the *same* host still reads as the same host, because a diagnosis
you can't correlate is worthless.

`tests/test_layering.py` turns the dependency rule in `docs/architecture.md` §3 into
a failing test. The one that matters: **`src/tools/` may never import `src/llm/`** —
a tool that asks a model something is steerable by whatever text reached its input,
and its input is untrusted log content.

## Documents

| Doc | What it settles |
| --- | --- |
| [`CLAUDE.md`](CLAUDE.md) | persistent repo context, domain, golden data-safety rule, design principles |
| [`docs/architecture.md`](docs/architecture.md) | layers, data contracts, agent state machine, the code/LLM split, build order and phase gates |
| [`docs/security-design.md`](docs/security-design.md) | trust boundaries, threat model, policy engine, prompt injection, HITL approval, audit |
| [`docs/study-plan.md`](docs/study-plan.md) | Month 1–2 排期：每周判据、时间预算、Gate、以及现在**不做**什么 |
| [`docs/case-template.md`](docs/case-template.md) | the case format — one file = knowledge base entry + test case + eval item |
| `docs/rag-design.md` | *(Phase 2)* chunking, hybrid retrieval, reranking |
| `docs/agent-design.md` | *(Phase 3)* loop, prompts, tool selection |

## The two rules that matter most

- **Golden rule (data):** never commit real customer data, hostnames, IPs, logs, or
  ticket text. Everything under `data/sanitized/` is sanitized or reconstructed.
- **Golden rule (safety):** the model proposes, code disposes. Read-only by default;
  destructive actions require a scoped, single-use, human approval the model cannot
  manufacture. See `docs/security-design.md` §17.

## Roadmap

```text
Phase 0  harvest cases + tool spec        ← now
Phase 1  skeleton ✓ · core contracts ✓ · ModelClient ✓ · analyze.py parser
Phase 2  RAG            gate: Recall@5 ≥ 80%
Phase 3  tools + single agent
Phase 4  workflow (LangGraph, durable state, resume)
Phase 5  MCP servers (db · backup · diagnostic)
Phase 6  productionize  gate: safety suite at 0 unsafe calls
Phase 7+ vLLM · GPU · CUDA        ← blocked until Phase 6 is green
```
