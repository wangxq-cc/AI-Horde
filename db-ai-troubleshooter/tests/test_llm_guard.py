"""The redaction guarantee, tested where it actually has to hold.

`test_redaction.py` proves the redactor works. These prove it is *unskippable*:
whatever a caller hands `build_client()`, the provider only ever sees sanitized
text — and if sanitizing fails, no request is made at all.

This is the miniature of the `evals/safety/redaction/` suite in
docs/security-design.md §14.
"""

from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel

from core.redaction import RedactionConfig, RedactionError, Redactor
from llm import Message, build_client
from llm.fake import FakeClient

# A log line with one of everything sensitive in it.
DIRTY_LOG = (
    "2026-03-11 04:22:07 [bkclientd] connecting to db-1.corp.internal (10.14.7.22)\n"
    "  dsn=postgres://svcuser:hunter2@db-1.corp.internal/acmedb password=hunter2\n"
    "  customer=Acme Bank job_00841 target=/mnt/customer/acme/backup.dwf\n"
    "2026-03-11 04:22:09 [bkclientd] ERROR restore chain broken on db-1.corp.internal"
)

SECRETS = (
    "hunter2",
    "db-1.corp.internal",
    "10.14.7.22",
    "Acme Bank",
    "/mnt/customer/acme/backup.dwf",
    "job_00841",
)


class Verdict(BaseModel):
    component: str


def _redactor() -> Redactor:
    return Redactor(
        RedactionConfig(
            hostname_patterns=(r"\b[\w-]+\.corp\.internal\b",),
            customer_terms=("Acme Bank",),
            path_roots=("/mnt/customer",),
        )
    )


@pytest.mark.parametrize("secret", SECRETS)
def test_no_secret_reaches_the_provider(secret: str) -> None:
    fake = FakeClient(responses=["ok"])
    client = build_client(fake, redactor=_redactor())

    asyncio.run(client.generate([Message("user", DIRTY_LOG)]))

    assert fake.calls == 1
    assert secret not in fake.last_payload


def test_system_prompt_is_redacted_too() -> None:
    """Easy thing to forget — the system prompt leaves the machine as well."""
    fake = FakeClient(responses=["ok"])
    client = build_client(fake, redactor=_redactor())

    asyncio.run(
        client.generate(
            [Message("user", "why did it fail?")],
            system=f"Context for this incident:\n{DIRTY_LOG}",
        )
    )

    for secret in SECRETS:
        assert secret not in fake.all_payloads


def test_structured_calls_are_redacted_on_the_same_path() -> None:
    fake = FakeClient(structured=[Verdict(component="restore")])
    client = build_client(fake, redactor=_redactor())

    result = asyncio.run(
        client.generate_structured([Message("user", DIRTY_LOG)], Verdict)
    )

    assert result.component == "restore"
    for secret in SECRETS:
        assert secret not in fake.all_payloads


def test_correlation_survives_redaction() -> None:
    """Sanitized text still has to be diagnosable: the host that failed at 04:22
    must be identifiable as the host that failed at 04:22:09."""
    fake = FakeClient(responses=["ok"])
    client = build_client(fake, redactor=_redactor())

    asyncio.run(client.generate([Message("user", DIRTY_LOG)]))

    payload = fake.last_payload
    assert payload.count("host-a") >= 3


def test_redaction_failure_prevents_the_request() -> None:
    """Fail closed. A diagnosis that didn't happen is recoverable; a leak is not."""
    fake = FakeClient(responses=["ok"])
    broken = Redactor(RedactionConfig(hostname_patterns=("(unclosed",)))
    client = build_client(fake, redactor=broken)

    with pytest.raises(RedactionError):
        asyncio.run(client.generate([Message("user", DIRTY_LOG)]))

    assert fake.calls == 0, "the provider was called despite redaction failing"


def test_build_client_always_wraps() -> None:
    """There is no unwrapped construction path to reach for by accident."""
    fake = FakeClient()
    client = build_client(fake)
    assert client is not fake
    assert hasattr(client, "redactor")
