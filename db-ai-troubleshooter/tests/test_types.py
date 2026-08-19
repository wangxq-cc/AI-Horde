"""Contract tests for core.types.

These pin the three constraints that exist to stop specific failure modes, so
that loosening one is a deliberate act with a red test attached rather than a
quiet edit.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from core.types import (
    Component,
    Diagnosis,
    Evidence,
    Hypothesis,
    Severity,
    Target,
    ToolRisk,
)


@pytest.fixture
def target() -> Target:
    return Target(db_kind="yashandb", db_version="23.x", platform="aarch64", os="kylin")


@pytest.fixture
def hypothesis() -> Hypothesis:
    return Hypothesis(
        cause="archive logs recycled before the restore chain was complete",
        confidence=0.7,
        evidence=[
            Evidence(
                source="log",
                ref="backup.log:1423",
                excerpt="recovery target time invalid: WAL segment unavailable",
            )
        ],
        disconfirming=[
            Evidence(
                source="tool",
                ref="get_backup_config()",
                excerpt="retention=7d, which should have covered the window",
            )
        ],
    )


def test_target_must_be_resolved() -> None:
    """Blank db kind/version is not an acceptable 'unknown' — reasoning about the
    wrong engine produces fluent, wrong answers."""
    with pytest.raises(ValidationError):
        Target(db_kind="  ", db_version="23.x", platform="x86_64", os="centos")


def test_hypothesis_requires_at_least_one_evidence() -> None:
    with pytest.raises(ValidationError):
        Hypothesis(cause="something broke", confidence=0.9, evidence=[])


def test_confidence_is_bounded() -> None:
    with pytest.raises(ValidationError):
        Hypothesis(
            cause="x",
            confidence=1.4,
            evidence=[Evidence(source="log", ref="a:1", excerpt="e")],
        )


def test_read_only_diagnosis_needs_no_approval(target: Target, hypothesis: Hypothesis) -> None:
    d = Diagnosis(
        target=target,
        component=Component.LOG_BACKUP,
        severity=Severity.CRITICAL,
        hypotheses=[hypothesis],
        recommendation="widen archive-log retention before the next PITR window",
    )
    assert d.requires_human_approval is False
    assert d.top is hypothesis


@pytest.mark.parametrize("risk", [ToolRisk.MUTATE, ToolRisk.DESTRUCTIVE])
def test_state_changing_recommendation_requires_approval(
    target: Target, hypothesis: Hypothesis, risk: ToolRisk
) -> None:
    d = Diagnosis(
        target=target,
        component=Component.RESTORE,
        severity=Severity.CRITICAL,
        hypotheses=[hypothesis],
        recommendation="re-run the restore from the last full backup",
        recommendation_risk=risk,
    )
    assert d.requires_human_approval is True
    assert risk.requires_approval is True


@pytest.mark.parametrize("risk", [ToolRisk.READ, ToolRisk.INSPECT])
def test_read_classes_auto_execute(risk: ToolRisk) -> None:
    assert risk.requires_approval is False


def test_diagnosis_serializes_round_trip(target: Target, hypothesis: Hypothesis) -> None:
    d = Diagnosis(
        target=target,
        component=Component.RESTORE,
        severity=Severity.WARNING,
        hypotheses=[hypothesis],
        recommendation="inspect the restore chain",
        unknowns=["could not reach the standby node"],
    )
    assert Diagnosis.model_validate_json(d.model_dump_json()) == d
