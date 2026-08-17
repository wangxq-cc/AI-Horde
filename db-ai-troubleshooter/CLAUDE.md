# CLAUDE.md — db-ai-troubleshooter

> Persistent context for this repo. Every Claude Code / Codex session reads this first.
> Keep the **Current phase** line updated as the project advances.

## What this project is
A **Database / Backup Troubleshooting Agent** built on top of my existing systems work.
It ingests a failure (backup/restore log, config, cluster state), reasons about the
root cause using a knowledge base of past cases, calls read-only diagnostic tools, and
proposes a root cause **with evidence** — never auto-executing destructive actions.

End goal is not "an AI chatbot." It is a real AI Systems project that layers
RAG → Tool Calling → Agent → MCP → Evaluation on top of my C++ / Linux / database /
backup-recovery / distributed-systems base. vLLM / GPU / CUDA come later, only after
the agent works end to end.

## Domain context (my real work)
- Platform: **drbksoft** — enterprise backup & recovery, by i2soft.
- Daemons: **bkclientd**, **sdatamgr** (C++17, Linux).
- Backup transport: **XBSA streaming** (primary), plus file-copy / SQL dump per DB.
- Mechanics: **PITR**, archive-log / WAL strategies, streaming restore, restore chains.
- Catalog (yasrman-style): `config.ini`, `catalog.meta`, `catalog.dwf`, `catalog/backup/`.
- Databases in scope: YashanDB, GaussDB, Oracle, DB2, MySQL/MariaDB, PostgreSQL,
  SQL Server, Redis, MongoDB, DM, KingbaseES, OceanBase, TiDB.
- Deployment: CentOS / Ubuntu; some domestic DBs run on Kylin / aarch64.
- Scripting: Python 3, Bash.

## Golden rule — data safety (non-negotiable)
- **NEVER commit real customer data, real hostnames, real IPs, real customer logs, or
  internal ticket text.** Everything in `data/sanitized/` is sanitized or synthetically
  reconstructed. See `docs/case-template.md`.
- If a cloud model is in use, only sanitized content may leave the machine.
- Treat every diagnostic tool as READ-ONLY by default (see Design principles).

## Current phase
**Phase 0 — harvesting real cases + reverse-engineering the tool spec.**
Not building the full agent yet. Update this line as phases advance (RAG → Tools →
Agent → MCP → Eval → Productionize → vLLM → GPU/CUDA).

## Repo structure
```
db-ai-troubleshooter/
├── CLAUDE.md
├── pyproject.toml
├── docs/            architecture.md, rag-design.md, agent-design.md, security-design.md, case-template.md
├── src/
│   ├── llm/         provider-agnostic model client (generate / generate_structured)
│   ├── ingest/      parsers: logs, configs, catalog metadata → chunks + metadata
│   ├── retrieval/   hybrid (keyword + vector) search, reranker
│   ├── tools/       fixed-schema diagnostic tools (READ-ONLY first)
│   ├── agent/       single-agent loop; later LangGraph workflow
│   ├── mcp/         db / backup / diagnostic MCP servers
│   └── api/         thin service entrypoint
├── evals/           dataset/ (labeled cases), retrieval/, agent/
├── tests/
├── data/sanitized/  case_NNN.md   (seed dataset — sanitized)
├── benchmarks/      vLLM / latency / throughput later
└── docker/
```

## Design principles
- **Single agent + many tools first.** No multi-agent until it's clearly justified.
- **Fixed tool schemas** (Pydantic models for inputs and results).
- **READ-ONLY by default.** Destructive DB/OS ops — restart, restore, delete backup,
  drop/alter, kill, truncate logs, rewrite catalog — are ⚠️ flagged and require explicit
  human approval. The agent never executes them on its own.
- **Shell tools = allowlist only** (`grep cat head tail ps df du free ip ss`), each with
  timeout + output cap + audit log + working-directory restriction.
- **Determinism lives in code, judgment lives in the LLM.** Permissions, retries,
  timeouts, validation, and state machine are code. The LLM only classifies, reasons,
  plans, and hypothesizes.
- **Provider-agnostic model client** — do not hardwire one vendor SDK.
- Inherited from my codebase discipline: always confirm target **DB + version** before
  reasoning (backup semantics differ radically across systems); never invent CLI/SQL/SDK
  syntax for any DB tool (RMAN, yasrman, pg_basebackup, XtraBackup, db2, Redis CLI…) —
  if unsure whether a command exists, say so.

## How Claude Code should help in this repo
- When I paste a real log, **act as the diagnostic agent**: identify component +
  severity, give ranked suspected causes each tied to evidence, and then **list every
  tool/input you needed** to get there (this list is the tool spec I'm building).
- When I ask to capture a case, produce `data/sanitized/case_NNN.md` following
  `docs/case-template.md`, scrubbing all identifiers and filling the Labels section so
  the case doubles as an eval.
- When writing Python, **target reproducing the manual diagnostic workflow**; prefer
  stdlib + Pydantic; async where I/O-bound; every capability gets a check in `evals/`.

## What I own (not the AI)
Problem definition · architecture · interfaces · security boundaries · evaluation design
· trade-offs · final root-cause judgment.
