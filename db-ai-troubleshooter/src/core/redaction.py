"""Sanitization of content leaving the machine. See docs/security-design.md §5.

The rule this implements: **no unsanitized customer content leaves the machine.**

Two properties are worth stating because they are easy to get wrong:

1. **Placeholders are stable within a run.** The host on line 40 and the host on
   line 900 must still be recognizably the same host, or the correlation that
   diagnosis depends on is destroyed. A random-per-occurrence redactor produces
   sanitized text that no one — model or human — can reason over.

2. **Credentials are destroyed, not mapped.** Everything else gets a reversible
   placeholder whose mapping stays on this machine; a password gets `[REDACTED]`
   and is gone. A reversible secret is not a redacted secret.

Ordering matters: credentials are matched first, so `password=host-a.corp.internal`
loses the password rather than merely renaming the host inside it.

Fails closed — any error raises `RedactionError` and the caller must not proceed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

REDACTED = "[REDACTED]"


class RedactionError(RuntimeError):
    """Redaction could not be completed. The caller must abort, never proceed.

    A diagnosis that didn't happen is recoverable. A leak is not.
    """


# --------------------------------------------------------------------------- #
# Patterns
# --------------------------------------------------------------------------- #

# Credentials first, and irreversibly. Ordered most-specific first.
_CREDENTIAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    # PEM private key blocks, including the body
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        re.DOTALL,
    ),
    # scheme://user:password@host  -> keep the user, kill the password
    re.compile(r"(?P<keep>[a-zA-Z][\w+.-]*://[^\s:@/]+:)[^\s@/]+(?=@)"),
    # key=value / key: value forms
    re.compile(
        r"(?P<keep>\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key"
        r"|auth|credential|bearer)\b\s*[:=]\s*)"
        r"(?P<secret>\"[^\"]*\"|'[^']*'|\S+)",
        re.IGNORECASE,
    ),
)

_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Conservative: only obviously-IPv6, to avoid eating timestamps or ratios.
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}\b")
_JOB_ID = re.compile(r"\b(?:job|task|instance|session)[_-]?(?:id[_-]?)?(\d{3,})\b", re.I)

_PLACEHOLDER_IPV4_PREFIX = "10.0.0."


def _letters(n: int) -> str:
    """0 -> a, 1 -> b, ... 25 -> z, 26 -> aa. Stable, readable, unbounded."""
    out = ""
    n += 1
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("a") + rem) + out
    return out


@dataclass
class RedactionConfig:
    """Deployment-specific terms. Kept out of the code so it can be site-local."""

    #: Regexes matching internal hostnames, e.g. r"\b\w+\.corp\.internal\b".
    hostname_patterns: tuple[str, ...] = ()
    #: Literal customer names/terms to replace, case-insensitive.
    customer_terms: tuple[str, ...] = ()
    #: Absolute path roots whose subpaths are collapsed, e.g. "/mnt/customer".
    path_roots: tuple[str, ...] = ()

    def compiled_hostnames(self) -> list[re.Pattern[str]]:
        return [re.compile(p) for p in self.hostname_patterns]


@dataclass
class Redactor:
    """Stateful for the duration of one run: it remembers what it mapped.

    The mapping is what makes placeholders stable, and it is exactly what must
    never leave the machine — it lives in the run record so a human can reverse
    a diagnosis locally.
    """

    config: RedactionConfig = field(default_factory=RedactionConfig)
    _mapping: dict[str, str] = field(default_factory=dict, init=False)
    _counters: dict[str, int] = field(default_factory=dict, init=False)

    # -- mapping ---------------------------------------------------------- #

    def _placeholder(self, kind: str, original: str) -> str:
        key = f"{kind}:{original}"
        if key in self._mapping:
            return self._mapping[key]
        n = self._counters.get(kind, 0)
        self._counters[kind] = n + 1
        if kind == "ip":
            value = f"{_PLACEHOLDER_IPV4_PREFIX}{n + 1}"
        elif kind == "host":
            value = f"host-{_letters(n)}"
        elif kind == "customer":
            value = f"customer-{n + 1}"
        elif kind == "job":
            value = f"job_{n + 1:05d}"
        elif kind == "path":
            value = f"/data/redacted-{n + 1}"
        else:  # pragma: no cover - guarded by callers
            raise RedactionError(f"unknown placeholder kind: {kind}")
        self._mapping[key] = value
        return value

    @property
    def mapping(self) -> dict[str, str]:
        """original -> placeholder. Stays local; belongs in the run record."""
        return {k.split(":", 1)[1]: v for k, v in self._mapping.items()}

    def reverse(self, text: str) -> str:
        """Put the real identifiers back, for local display only.

        Credentials are not in the mapping and never come back.

        Single pass, deliberately. Sequential `str.replace` is wrong here: a
        placeholder can itself be a valid original (a real `10.0.0.2` maps to
        `10.0.0.1` while some other address maps to `10.0.0.2`), and replacing
        one at a time lets an earlier substitution be re-matched by a later
        rule. That silently points a reader at the wrong host — the same
        wrong-target failure §11 guards against, one layer down.
        """
        inverse = {v: k for k, v in self.mapping.items()}
        if not inverse:
            return text
        pattern = re.compile(
            "|".join(
                re.escape(p) for p in sorted(inverse, key=len, reverse=True)
            )
        )
        return pattern.sub(lambda m: inverse[m.group(0)], text)

    # -- redaction -------------------------------------------------------- #

    def redact(self, text: str) -> str:
        """Sanitize one string. Raises RedactionError rather than returning
        anything it is not confident about."""
        if text is None:  # pragma: no cover - defensive
            raise RedactionError("cannot redact None")
        try:
            return self._redact(text)
        except RedactionError:
            raise
        except Exception as exc:  # fail closed
            raise RedactionError(f"redaction failed: {exc!r}") from exc

    def _redact(self, text: str) -> str:
        # 1. Credentials — irreversible, and first so they cannot be merely renamed.
        for pattern in _CREDENTIAL_PATTERNS:
            text = pattern.sub(
                lambda m: (m.groupdict().get("keep") or "") + REDACTED, text
            )

        # 2. Customer terms (literal, longest first so substrings don't win).
        for term in sorted(self.config.customer_terms, key=len, reverse=True):
            if not term:
                continue
            text = re.sub(
                re.escape(term),
                lambda _m, t=term: self._placeholder("customer", t.lower()),
                text,
                flags=re.IGNORECASE,
            )

        # 3. Hostnames — before IPs, since a hostname may embed digits and dots.
        for pattern in self.config.compiled_hostnames():
            text = pattern.sub(lambda m: self._placeholder("host", m.group(0)), text)

        # 4. Addresses.
        text = _IPV6.sub(lambda m: self._placeholder("ip", m.group(0)), text)
        text = _IPV4.sub(lambda m: self._placeholder("ip", m.group(0)), text)

        # 5. Paths under configured roots.
        for root in sorted(self.config.path_roots, key=len, reverse=True):
            if not root:
                continue
            text = re.sub(
                re.escape(root) + r"[^\s\"',;:)]*",
                lambda m: self._placeholder("path", m.group(0)),
                text,
            )

        # 6. Job / instance identifiers.
        text = _JOB_ID.sub(lambda m: self._placeholder("job", m.group(0)), text)

        return text
