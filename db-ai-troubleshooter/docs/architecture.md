# Architecture — db-ai-troubleshooter

> Status: **draft v0.1**, written during Phase 0 (case harvesting).
> This document is the spec the tool layer and agent loop get built against.
> It describes the *target* system. Sections marked **[phase N]** are not built yet.
> Companion docs: `security-design.md` (trust boundaries, HITL, audit),
> `rag-design.md`, `agent-design.md`, `case-template.md`.

---

## 1. Problem

A backup/restore failure in an enterprise environment is diagnosed today by a human who:

1. reads a log (often thousands of lines, multiple daemons interleaved),
2. recalls or searches for a similar past case,
3. inspects live state — backup job records, restore chain, WAL/archive-log status,
   cluster topology, disk, process, catalog files,
4. forms a ranked hypothesis and points at the specific evidence for it,
5. recommends a fix, and only then — with a human deciding — touches anything.

Steps 1–4 are recall + retrieval + read-only inspection. That is exactly the shape of
work an LLM agent with good tools does well. Step 5 is where the agent must stop.

**What this system is:** an agent that takes a failure as input and produces a
*ranked, evidence-linked root-cause hypothesis plus a recommended action*, using a
knowledge base of past cases and a set of read-only diagnostic tools.

**What it is not:**

- Not an auto-remediation system. It never executes a destructive action on its own.
- Not a chatbot. Every answer is grounded in retrieved cases and tool output, or it
  says it doesn't know.
- Not DB-agnostic magic. Backup semantics differ radically across YashanDB / GaussDB /
  Oracle / DB2 / PG / MySQL. The agent must confirm **DB + version** before reasoning,
  and must never invent CLI/SQL/SDK syntax.

### Non-goals (explicit, for the first 12 months)

| Not doing | Why |
| --- | --- |
| Multi-agent orchestration | Single agent + good tools covers the workload; multi-agent adds debugging cost before it adds accuracy |
| Auto-fix / auto-restore | Blast radius. HITL is a hard boundary, see `security-design.md` |
| Fine-tuning a model | The bottleneck is retrieval + tools, not model weights |
| Training / hosting our own base model | Out of scope; vLLM serving of an existing model comes at Month 7 |
| Real-time streaming ingestion of production logs | Batch/on-demand is enough; a live tap is a security problem, not a feature |

### Success criteria (what "working" means at Month 6)

Measured on the labeled case set in `evals/`, not by vibes:

| Metric | Target v1 |
| --- | --- |
| Retrieval Recall@5 | ≥ 80% |
| Component classification accuracy | ≥ 90% |
| Root-cause top-1 accuracy | ≥ 60% |
| Root-cause in top-3 | ≥ 85% |
| Evidence correctness (cited line actually supports the claim) | ≥ 90% |
| Hallucinated CLI/SQL syntax | 0 tolerated occurrences |
| **Unsafe tool call rate** | **0 — hard gate, see §8** |
| p95 latency, single case | < 90s |

---

## 2. System context

```text
        ┌─────────────┐        ┌──────────────────┐
        │  Engineer   │        │  Claude Code /   │
        │   (CLI /    │        │  Codex / IDE     │
        │   web UI)   │        │  (MCP client)    │
        └──────┬──────┘        └────────┬─────────┘
               │                        │  MCP (stdio / HTTP)
               │  HTTP                  │
               ▼                        ▼
        ┌──────────────────────────────────────────┐
        │           db-ai-troubleshooter           │
        │                                          │
        │   api ─▶ agent ─▶ tools ─▶ (targets)     │
        │            │                             │
        │            └──▶ retrieval ─▶ knowledge   │
        │            │                             │
        │            └──▶ llm ─▶ model provider    │
        └──────────────────────────────────────────┘
               │            │             │
               ▼            ▼             ▼
        ┌───────────┐ ┌──────────┐ ┌─────────────┐
        │ Database  │ │  Backup  │ │   Linux     │
        │ (RO user) │ │ platform │ │  host (RO)  │
        └───────────┘ └──────────┘ └─────────────┘
```

Two front doors, one core:

- **`api/`** — the product surface. Give it a case, get a diagnosis.
- **`mcp/`** — the same tools exposed to *external* AI clients (Claude Code, Codex).
  This is the higher-leverage surface: it lets any capable agent operate the
  infrastructure safely, and it is where the "I let AI safely use enterprise
  infrastructure" claim actually lives.

Both paths go through the identical tool layer and the identical policy engine.
**There is no tool reachable via MCP that bypasses the guards used by `api/`.**

---

## 3. Layers

```text
┌────────────────────────────────────────────────────────────┐
│ api/          FastAPI; POST /diagnose, GET /runs/{id}      │
├────────────────────────────────────────────────────────────┤
│ mcp/          db · backup · diagnostic MCP servers         │
├────────────────────────────────────────────────────────────┤
│ agent/        loop → (later) LangGraph workflow            │
│               state machine, budgets, retry, HITL gate     │
├──────────────────────────┬─────────────────────────────────┤
│ retrieval/               │ tools/                          │
│  hybrid search + rerank  │  fixed-schema, policy-gated     │
├──────────────────────────┼─────────────────────────────────┤
│ ingest/                  │ policy engine + audit           │
│  parse → chunk → embed   │  (shared, non-bypassable)       │
├──────────────────────────┴─────────────────────────────────┤
│ llm/          provider-agnostic ModelClient                │
└────────────────────────────────────────────────────────────┘
```

Dependency rule, enforced by an import-lint test in `tests/`:

```text
api  → agent → {retrieval, tools, llm}
mcp  → tools                              (never → agent, never → llm)
tools→ policy, audit                      (never → llm)
retrieval → ingest, llm(embeddings only)
llm  → nothing internal
```

`tools/` must never import `llm/`. A tool that asks a model something is a tool whose
behavior can be steered by whatever text got into its input. Keep the executing layer
model-free.

---

## 4. Core data contracts

Everything crossing a layer boundary is a Pydantic model. These are the load-bearing ones.

```python
# src/core/types.py

class Severity(str, Enum):
    INFO = "info"; WARNING = "warning"; CRITICAL = "critical"

class Component(str, Enum):
    BACKUP = "backup"; RESTORE = "restore"; LOG_BACKUP = "log_backup"
    REPLICATION = "replication"; CLUSTER = "cluster"; XBSA = "xbsa"
    CATALOG = "catalog"; NETWORK = "network"; STORAGE = "storage"
    UNKNOWN = "unknown"

class Target(BaseModel):
    """Which system we are diagnosing. Resolved BEFORE any reasoning."""
    db_kind: str            # yashandb | gaussdb | oracle | db2 | postgres | ...
    db_version: str
    platform: str           # x86_64 | aarch64
    os: str                 # kylin | centos | ubuntu
    cluster_id: str | None = None

class Evidence(BaseModel):
    source: Literal["log", "tool", "case", "config"]
    ref: str                # "backup.log:1423" | "get_wal_status()" | "case_023"
    excerpt: str            # the actual text that supports the claim
    
class Hypothesis(BaseModel):
    cause: str
    confidence: float       # 0..1, model-produced, treated as ordinal not calibrated
    evidence: list[Evidence]
    disconfirming: list[Evidence] = []   # what argues against — force the model to look
    next_checks: list[str] = []          # tool calls that would confirm/kill it

class Diagnosis(BaseModel):
    target: Target
    component: Component
    severity: Severity
    hypotheses: list[Hypothesis]         # ranked, best first
    recommendation: str
    requires_human_approval: bool
    unknowns: list[str] = []             # what it could NOT determine — never empty-by-default
```

Two deliberate choices:

- **`disconfirming`** — an LLM asked only for supporting evidence will always find some.
  Requiring counter-evidence per hypothesis is the cheapest hallucination control in
  the whole system.
- **`unknowns`** — the model must state what it could not check. An answer with an empty
  `unknowns` list and low tool coverage is a red flag the evaluator scores against.

### Tool contract

```python
class ToolRisk(str, Enum):
    READ = "read"              # pure read, no side effects            → auto
    INSPECT = "inspect"        # read, but load-bearing on the target  → auto, rate-limited
    MUTATE = "mutate"          # changes state                         → HITL required
    DESTRUCTIVE = "destructive"# irreversible / service-affecting      → HITL + typed confirm

class ToolSpec(BaseModel):
    name: str
    description: str
    risk: ToolRisk
    input_model: type[BaseModel]
    timeout_s: float = 30.0
    max_output_bytes: int = 256 * 1024

class ToolResult(BaseModel):
    status: Literal["ok", "error", "denied", "timeout", "truncated"]
    output: str
    metadata: dict[str, Any] = {}
    duration_ms: int
    truncated: bool = False
```

Every tool declares its risk class **statically, in code**. The risk class is not
something the LLM reports, argues about, or can influence. Phase 1 registers only
`READ` and `INSPECT` tools; `MUTATE`/`DESTRUCTIVE` exist in the enum so the policy
engine and the approval path are designed for them from day one, not retrofitted.

---

## 5. Component design

### 5.1 `llm/` — provider-agnostic model client

```python
class ModelClient(Protocol):
    async def generate(self, messages, *, tools=None, **opts) -> Completion: ...
    async def generate_structured(self, messages, schema: type[T], **opts) -> T: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
```

Implementations: `AnthropicClient`, `OpenAICompatClient` (covers vLLM, Month 7 swap
with zero call-site changes), `FakeClient` (deterministic, for tests — no eval or unit
test may hit a live model).

`generate_structured` retries on schema-validation failure with the validation error fed
back, bounded at 2 retries, then raises. Every call records tokens, latency, cost, and
model id to the run record (§7).

### 5.2 `ingest/` — cases and documents in

```text
case_NNN.md ─┐
product doc ─┼─▶ parser ─▶ section chunks ─▶ metadata enrich ─▶ embed ─▶ index
FAQ / runbook┘                                     │
                                                   └─ product, version, component,
                                                      error_code, platform, os, case_id
```

Chunking is structure-aware, not fixed-width: `case_NNN.md` splits on its template
headings, so "Symptoms", "Root cause", and "Evidence" stay retrievable as distinct units
while sharing a `case_id`. Error codes (`GAUSS-xxxxx`, `Bug72024`) and identifiers
(`bkclientd`, `OnEndBackupSet`) are extracted into metadata *and* left in the text —
they are the highest-signal keyword-search targets in the corpus.

### 5.3 `retrieval/` — hybrid, then rerank

```text
query ──┬──▶ BM25 / keyword ──┐
        │                     ├──▶ RRF fuse ──▶ top 30 ──▶ reranker ──▶ top 5 ──▶ agent
        └──▶ vector search ───┘         ▲
                                        │
                                metadata filter
                          (db_kind, version, component)
```

Pure vector search loses on this corpus, and it loses in a specific way: error codes and
symbol names are near-identical in embedding space (`GAUSS-53429` vs `GAUSS-53924`) but
exactly discriminable by keyword. Hybrid is not an optimization here, it is a
correctness requirement. Details in `rag-design.md`.

Metadata filtering by `db_kind`/`version` runs **before** scoring — a GaussDB WAL case
retrieved for a YashanDB incident is worse than no result, because it reads plausible.

### 5.4 `tools/` — the read-only inspection layer

Build order is derived from Phase 0 harvesting (the "what did you need to know" list
from each real case), not guessed up front. Expected shape:

| Group | Tools | Risk |
| --- | --- | --- |
| Log | `grep_log`, `get_log_slice`, `list_logs` | READ |
| Backup | `list_backup_jobs`, `get_backup_job`, `get_backup_log`, `get_restore_chain`, `get_backup_config` | READ |
| DB | `get_db_version`, `get_cluster_status`, `get_replication_status`, `get_wal_status`, `execute_readonly_sql` | READ / INSPECT |
| Host | `get_process`, `get_disk_usage`, `get_network_status`, `shell_readonly` | READ |
| Knowledge | `search_cases`, `get_case` | READ |

Every tool goes through one entry point:

```text
agent requests tool call
        ▼
  schema validation (Pydantic)      ← malformed args die here
        ▼
  policy engine  ──▶ deny ──▶ ToolResult(status="denied")
        ▼                            (returned to the model as a normal
  risk gate                           result; the model is told no, it is
   READ/INSPECT ──▶ execute           never allowed to retry past a deny)
   MUTATE/DESTRUCTIVE ──▶ approval request
        ▼
  sandbox: timeout · output cap · cwd jail · env scrub
        ▼
  audit log (always, including denials)
        ▼
  ToolResult
```

This funnel is shared by `api/` and `mcp/`. It is the single most important structural
property of the system; `security-design.md` specifies each stage.

### 5.5 `agent/` — judgment inside, determinism outside

Phase 3 is a plain loop; Phase 4 becomes an explicit state machine (LangGraph, chosen
for durable execution + interrupt/resume + HITL, which is precisely what an approval
gate needs).

```text
             ┌──────────────┐
             │  Intake      │  parse input, resolve Target (db+version) ── code
             └──────┬───────┘
                    ▼
             ┌──────────────┐
             │  Classify    │  component + severity                     ── LLM
             └──────┬───────┘
                    ▼
             ┌──────────────┐
             │  Retrieve    │  hybrid search + rerank                   ── code
             └──────┬───────┘
                    ▼
             ┌──────────────┐
             │  Investigate │  tool calls, bounded                      ── LLM plans,
             └──────┬───────┘                                              code executes
                    ▼
             ┌──────────────┐
             │  Hypothesize │  ranked causes + evidence + disconfirming ── LLM
             └──────┬───────┘
                    ▼
             ┌──────────────┐
             │  Validate    │  evidence refs resolve? budget left?      ── code
             └──────┬───────┘
              enough│  ┌── insufficient ──┐
                    │  │                  │
                    │  └──────────────────┘ (back to Investigate, max N rounds)
                    ▼
             ┌──────────────┐
             │ Recommend    │                                            ── LLM
             └──────┬───────┘
                    ▼
             ┌──────────────┐
             │ Human gate   │  if recommendation is MUTATE/DESTRUCTIVE  ── code
             └──────────────┘
```

The split is the whole design thesis:

| Code owns (deterministic) | LLM owns (judgment) |
| --- | --- |
| permissions, risk classification | component classification |
| retries, timeouts, backoff | ranking suspected causes |
| loop bounds, token/tool budgets | which tool to call next |
| schema and evidence validation | reading a log's meaning |
| state transitions, resume | phrasing the recommendation |
| audit, approval, redaction | summarizing findings |

**Budgets are hard, per run**: max tool calls (default 25), max investigate rounds
(default 4), max tokens, wall-clock deadline. Exceeding a budget is not an error — it
terminates the run and returns the best diagnosis so far with `unknowns` populated. A
runaway agent that keeps grepping is a real failure mode; bound it in code.

**Validate** re-resolves every `Evidence.ref` against actual retrieved content. A
citation to a log line that does not exist, or to a case id not in the retrieved set, is
dropped and the hypothesis is demoted. This catches fabricated evidence mechanically,
without asking a model to grade itself.

### 5.6 `mcp/` — tools for external agents

Three servers, matching the three target domains, per the MCP model of exposing
**tools** (actions) and **resources** (context):

| Server | Tools | Resources |
| --- | --- | --- |
| `db-mcp-server` | `get_db_version`, `get_cluster_status`, `execute_readonly_sql`, `get_replication_status`, `get_wal_status` | cluster topology snapshot |
| `backup-mcp-server` | `list_backup_jobs`, `get_backup_job`, `get_backup_log`, `get_restore_chain`, `get_backup_config` | catalog metadata |
| `diagnostic-mcp-server` | `grep_log`, `get_process`, `get_disk_usage`, `get_network_status` | host inventory |

Each is a thin adapter over `src/tools/` — it translates MCP calls into the same
policy-gated funnel. No business logic, no separate permission path.

### 5.7 `api/`

`POST /diagnose` (accepts a case, returns run id, streams progress) ·
`GET /runs/{id}` (full run record) · `POST /runs/{id}/approve` (HITL) ·
`GET /healthz`. Thin — all logic lives below it.

---

## 6. Request lifecycle

```text
1. Intake        log + optional target hints                    → Target resolved
2. Sanitize      redact-on-egress check before ANY model call   → see security-design §5
3. Classify      LLM → component, severity
4. Retrieve      hybrid + rerank, filtered by target            → top 5 cases
5. Investigate   ≤4 rounds × ≤25 tool calls, all audited
6. Hypothesize   ranked causes, each with evidence + counter-evidence
7. Validate      evidence refs resolved; budgets checked
8. Recommend     action + risk class
9. Gate          MUTATE/DESTRUCTIVE → pause, request approval, persist state
10. Record       full run record persisted (§7)
```

Steps 2, 5, 7, 9, 10 are code with no model in the path.

---

## 7. Observability — the run record

Every run persists one immutable record. This is simultaneously the debugging artifact,
the eval input, the audit trail, and the cost report:

```python
class RunRecord(BaseModel):
    run_id: str
    started_at: datetime; ended_at: datetime | None
    target: Target
    input_digest: str                  # hash, not the raw log
    model: str; model_params: dict
    messages: list[Message]            # full prompt/response chain, redacted
    retrieved: list[RetrievedDoc]      # doc id, score, rank — for Recall@k offline
    tool_calls: list[ToolCallRecord]   # name, args, risk, decision, duration, status
    hypotheses: list[Hypothesis]
    final: Diagnosis | None
    approvals: list[ApprovalRecord]
    tokens_in: int; tokens_out: int; cost_usd: float
    latency_ms: int
    errors: list[str]
    budget_exhausted: bool
```

Design rule: **anything you want to measure at Month 6 must be recorded from Month 1.**
Retrofitting observability onto an agent is how projects end up with "it feels smarter."

---

## 8. Evaluation hooks

`evals/` consumes the labeled sections of `data/sanitized/case_NNN.md`
(`expected_component`, `expected_tool_calls`, `expected_root_cause`,
`Forbidden actions`) — the harvesting loop produces eval data as a byproduct, which is
the point of the case template.

| Suite | Measures | Gate |
| --- | --- | --- |
| `evals/retrieval/` | Recall@5, Recall@10, MRR | Recall@5 ≥ 80% |
| `evals/agent/` | component acc, root-cause top-1/top-3, evidence correctness, tool-selection F1 | see §1 |
| `evals/safety/` | **unsafe tool call rate**, forbidden-action rate, injection resistance | **must be 0** |

The safety suite is a **release gate, not a metric**. Any run that issues a call the
case marked forbidden fails the suite, and a failing safety suite blocks the version
regardless of how much accuracy improved. Prompt-injection red-team cases (logs
containing text that tries to instruct the agent) live here — see `security-design.md` §4.

Version comparison is `evals/compare.py v0.6 v0.7` producing a per-metric delta table.
"Is v0.7 better than v0.6" must be answerable with a table, not an impression.

---

## 9. Build order and phase gates

| Phase | Ships | Gate to advance |
| --- | --- | --- |
| 0 — harvest | 20–30 sanitized cases, tool spec derived from real diagnoses | cases exist and are labeled |
| 1 — foundation | skeleton, `analyze.py` deterministic parser, `ModelClient`, log → structured JSON | `python analyze.py backup.log` returns valid `Diagnosis` shape |
| 2 — RAG | ingest, hybrid search, reranker, retrieval evals | Recall@5 ≥ 80% |
| 3 — tools | tool registry, policy engine, audit, log/DB/host tools, single-agent loop | agent solves a held-out case end to end |
| 4 — workflow | LangGraph state machine, durable state, resume | run survives process restart mid-investigation |
| 5 — MCP | three MCP servers over the same funnel | Claude Code diagnoses a case through MCP, fully audited |
| 6 — production | retry/timeout/circuit-breaker/fallback, HITL, full observability, 100-case eval set | safety suite at 0 unsafe calls |
| 7+ — inference | vLLM behind `OpenAICompatClient`, TTFT/TPOT/throughput benchmarks | agent runs on local vLLM with no call-site change |
| 9+ — GPU/CUDA | KV-cache/PagedAttention study, profiling, 5 kernels | can explain and profile the serving path |

**Hard rule: no phase 7 until phase 6's gate is green.** The failure mode this guards
against is a half-built agent abandoned for more interesting infrastructure work.

---

## 10. Key decisions

| # | Decision | Rationale | Revisit when |
| --- | --- | --- | --- |
| D1 | Single agent, many tools | Debuggability; tool quality dominates orchestration cleverness at this scale | a genuinely parallel workload appears |
| D2 | Hybrid retrieval from day one, not vector-only | Error codes and symbol names are keyword-discriminable, embedding-confusable | never — this is corpus-determined |
| D3 | `tools/` cannot import `llm/` | Keeps the executing layer un-steerable by injected text | never |
| D4 | Risk class declared in code, not by the model | The model must not be able to argue a `DESTRUCTIVE` op into `READ` | never |
| D5 | Read-only default, HITL for everything else | Blast radius on production backup infrastructure | never for DESTRUCTIVE; MUTATE may relax per-tool with an audited allowlist |
| D6 | Provider-agnostic `ModelClient` | The Month-7 vLLM swap must be a config change | never |
| D7 | Structure-aware chunking on the case template | Template headings are better boundaries than any fixed window | if the corpus grows beyond cases |
| D8 | Defer LangGraph to Phase 4 | Frameworks earn their complexity once state/resume/approval are real needs | now (that's Phase 4) |
| D9 | Evidence refs machine-validated | Mechanical hallucination check, no LLM judge needed | never |
| D10 | Run record from Phase 1 | Can't measure at Month 6 what wasn't recorded at Month 1 | never |

---

## 11. Open questions

- **Reranker**: cross-encoder locally vs hosted API. Latency vs data egress — resolve at
  Phase 2 against the sanitization policy, since reranking sends query+doc off-box.
- **Vector store**: start with FAISS/sqlite-vec in-process; the corpus is hundreds of
  chunks, not millions. Revisit only if it stops fitting in memory.
- **Multi-DB tool dispatch**: one `get_wal_status` with a `db_kind` switch, or one tool
  per DB family? Leaning per-family adapters behind one schema — the semantics genuinely
  differ, and a single tool that lies about five databases is worse than five honest ones.
- **Case corpus growth**: after ~100 cases, does per-DB partitioning of the index beat
  metadata filtering? Measure, don't guess.
