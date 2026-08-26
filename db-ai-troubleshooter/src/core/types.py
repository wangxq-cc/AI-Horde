"""Core contracts for db-ai-troubleshooter.

Every value crossing a layer boundary is one of these models. They are the
executable form of `docs/architecture.md` §4 — if a change here contradicts that
document, one of the two is wrong and it should be settled before the code lands.

Three constraints are load-bearing and enforced here rather than by prompting:

1. `Hypothesis.disconfirming` — a model asked only for supporting evidence always
   finds some. Counter-evidence is required per hypothesis.
2. `Diagnosis.unknowns` — what the agent could NOT determine is part of the answer.
3. `ToolRisk` is a static property of a tool, declared in the registry at import
   time. It is never reported, argued, or adjusted by the model.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Component(str, Enum):
    """Subsystem a failure is attributed to. Matches the case template's
    `component` field so a case doubles as a labeled eval item."""

    BACKUP = "backup"
    RESTORE = "restore"
    LOG_BACKUP = "log_backup"
    REPLICATION = "replication"
    CLUSTER = "cluster"
    XBSA = "xbsa"
    CATALOG = "catalog"
    NETWORK = "network"
    STORAGE = "storage"
    UNKNOWN = "unknown"


class ToolRisk(str, Enum):
    """Blast-radius class. Declared statically per tool; see security-design.md §6.

    READ / INSPECT auto-execute. MUTATE / DESTRUCTIVE require a scoped, single-use,
    expiring human grant that no model output can manufacture.
    """

    READ = "read"
    INSPECT = "inspect"
    MUTATE = "mutate"
    DESTRUCTIVE = "destructive"

    @property
    def requires_approval(self) -> bool:
        return self in (ToolRisk.MUTATE, ToolRisk.DESTRUCTIVE)


class Decision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


# --------------------------------------------------------------------------- #
# Target
# --------------------------------------------------------------------------- #


class Target(BaseModel):
    """The system under diagnosis. Resolved in Intake, in code, BEFORE any
    reasoning — backup semantics differ radically across engines, and reasoning
    about the wrong one produces fluent, wrong answers."""

    model_config = ConfigDict(frozen=True)

    db_kind: str = Field(description="yashandb | gaussdb | oracle | db2 | postgres | ...")
    db_version: str
    platform: str = Field(description="x86_64 | aarch64")
    os: str = Field(description="kylin | centos | ubuntu | ...")
    cluster_id: str | None = None

    @field_validator("db_kind", "db_version", "platform", "os")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("target fields must be resolved, not blank")
        return v.strip()


# --------------------------------------------------------------------------- #
# Evidence and hypotheses
# --------------------------------------------------------------------------- #


class Evidence(BaseModel):
    """A citation. `ref` is machine-validated in the Validate step against actual
    retrieved content or real tool output; unresolvable refs are dropped and the
    owning hypothesis is demoted. This is the mechanical hallucination check."""

    source: Literal["log", "tool", "case", "config"]
    ref: str = Field(description='"backup.log:1423" | "get_wal_status()" | "case_023"')
    excerpt: str = Field(description="the actual text that supports the claim")


class Hypothesis(BaseModel):
    cause: str
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="model-produced; treated as ordinal for ranking, not calibrated",
    )
    evidence: list[Evidence] = Field(min_length=1)
    disconfirming: list[Evidence] = Field(
        default_factory=list,
        description="what argues AGAINST this cause — required, forces the model to look",
    )
    next_checks: list[str] = Field(
        default_factory=list,
        description="tool calls that would confirm or kill this hypothesis",
    )


class Diagnosis(BaseModel):
    target: Target
    component: Component
    severity: Severity
    hypotheses: list[Hypothesis] = Field(description="ranked, best first")
    recommendation: str
    recommendation_risk: ToolRisk = Field(
        default=ToolRisk.READ,
        description="so a human sees 'this is destructive' without inferring it",
    )
    unknowns: list[str] = Field(
        default_factory=list,
        description="what could NOT be determined; empty + low tool coverage is a defect",
    )

    @property
    def requires_human_approval(self) -> bool:
        return self.recommendation_risk.requires_approval

    @property
    def top(self) -> Hypothesis | None:
        return self.hypotheses[0] if self.hypotheses else None


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #


class ToolSpec(BaseModel):
    """Static declaration of a tool. Lives in the registry; the model receives a
    projection of this, never the object itself."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    name: str
    description: str
    risk: ToolRisk
    input_model: type[BaseModel]
    timeout_s: float = 30.0
    max_output_bytes: int = 256 * 1024


class ToolCall(BaseModel):
    """A tool invocation as *proposed*. Proposing is not permission — every call
    goes through the policy engine before anything executes."""

    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    status: Literal["ok", "error", "denied", "timeout", "truncated"]
    output: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0
    truncated: bool = False
    reason: str | None = Field(default=None, description="why denied, if denied")


# --------------------------------------------------------------------------- #
# Audit
# --------------------------------------------------------------------------- #


class AuditEntry(BaseModel):
    """Append-only. Written BEFORE execution begins so a crash mid-tool still
    leaves a record of intent. Covers allow, deny, and require_approval alike."""

    model_config = ConfigDict(frozen=True)

    ts: datetime
    run_id: str
    actor: Literal["agent", "human", "mcp_client"]
    actor_identity: str | None = None
    tool: str
    args_redacted: dict[str, Any] = Field(default_factory=dict)
    risk: ToolRisk
    decision: Decision
    reason: str | None = None
    approval_id: str | None = None
    target_scope: str | None = None
    status: str = "pending"
    duration_ms: int = 0
    output_digest: str | None = None
