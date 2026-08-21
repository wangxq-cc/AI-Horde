"""Tests for core.redaction — docs/security-design.md §5.

The two properties that carry the weight, and would be easy to regress:
placeholders are stable within a run, and credentials are irreversible.
"""

from __future__ import annotations

import pytest

from core.redaction import REDACTED, RedactionConfig, RedactionError, Redactor


@pytest.fixture
def redactor() -> Redactor:
    return Redactor(
        RedactionConfig(
            hostname_patterns=(r"\b[\w-]+\.corp\.internal\b",),
            customer_terms=("Acme Bank", "Acme"),
            path_roots=("/mnt/customer",),
        )
    )


# -- credentials: destroyed, never mapped ----------------------------------- #


@pytest.mark.parametrize(
    "text, secret",
    [
        ("db connect password=hunter2 ok", "hunter2"),
        ("PASSWORD: 's3cr3t!' loaded", "s3cr3t!"),
        ('token="abc.def.ghi"', "abc.def.ghi"),
        ("api_key=AKIA1234567890", "AKIA1234567890"),
        ("postgres://svcuser:topsecret@db-1/prod", "topsecret"),
    ],
)
def test_credentials_are_destroyed(redactor: Redactor, text: str, secret: str) -> None:
    out = redactor.redact(text)
    assert secret not in out
    assert REDACTED in out


def test_private_key_block_is_destroyed(redactor: Redactor) -> None:
    text = (
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA...\n"
        "-----END RSA PRIVATE KEY-----"
    )
    out = redactor.redact(text)
    assert "MIIEowIBAAKCAQEA" not in out
    assert out.strip() == REDACTED


def test_credentials_are_not_reversible(redactor: Redactor) -> None:
    """Everything else round-trips locally; a password does not come back."""
    out = redactor.redact("host db-1.corp.internal password=hunter2")
    assert "hunter2" not in redactor.reverse(out)
    assert "db-1.corp.internal" in redactor.reverse(out)


def test_credential_beats_hostname(redactor: Redactor) -> None:
    """Ordering: a password that looks like a host must be destroyed, not renamed."""
    out = redactor.redact("password=db-9.corp.internal")
    assert "db-9.corp.internal" not in out
    assert REDACTED in out


# -- stable mapping ---------------------------------------------------------- #


def test_same_host_gets_same_placeholder(redactor: Redactor) -> None:
    """Line 40 and line 900 must still be recognizably the same host."""
    out = redactor.redact(
        "04:22 db-1.corp.internal failed\n"
        "04:25 db-2.corp.internal took over\n"
        "05:01 db-1.corp.internal failed again"
    )
    first, second, third = (line.split()[1] for line in out.splitlines())
    assert first == third
    assert first != second


def test_stability_holds_across_separate_calls(redactor: Redactor) -> None:
    a = redactor.redact("db-1.corp.internal")
    b = redactor.redact("see also db-1.corp.internal")
    assert a in b


def test_ips_hosts_customers_and_jobs_are_replaced(redactor: Redactor) -> None:
    out = redactor.redact(
        "Acme Bank job_00841 on db-1.corp.internal (10.14.7.22) wrote /mnt/customer/x/y.bak"
    )
    for original in (
        "Acme Bank",
        "job_00841",
        "db-1.corp.internal",
        "10.14.7.22",
        "/mnt/customer/x/y.bak",
    ):
        assert original not in out
    assert "host-a" in out
    assert "customer-1" in out


def test_reverse_restores_identifiers(redactor: Redactor) -> None:
    original = "db-1.corp.internal at 10.14.7.22"
    assert redactor.reverse(redactor.redact(original)) == original


def test_mapping_is_exposed_for_the_run_record(redactor: Redactor) -> None:
    redactor.redact("db-1.corp.internal")
    assert "db-1.corp.internal" in redactor.mapping


# -- fail closed ------------------------------------------------------------- #


def test_bad_config_raises_rather_than_passing_text_through() -> None:
    """A broken redactor must not degrade into a pass-through."""
    broken = Redactor(RedactionConfig(hostname_patterns=("(unclosed",)))
    with pytest.raises(RedactionError):
        broken.redact("db-1.corp.internal password=hunter2")


def test_reverse_is_single_pass() -> None:
    """Regression: a placeholder can also be a valid original.

    Here the real `10.0.0.2` maps to `10.0.0.1`, and a second address maps to
    `10.0.0.2`. Reversing one substitution at a time re-matches the first
    result with the second rule and reports both hosts as the same machine.
    """
    r = Redactor(RedactionConfig())
    text = "primary 10.0.0.2 standby 192.168.1.5"
    assert r.reverse(r.redact(text)) == text
