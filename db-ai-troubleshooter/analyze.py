#!/usr/bin/env python3
"""analyze.py — entry point for diagnosing a single backup/restore failure.

    python analyze.py backup.log --db yashandb --version 23.x

STATUS: stub. The deterministic log parser behind this is Phase 1 / Week 2 and is
written BY HAND, on purpose — it is how the shape of Python gets learned, and the
target output is already known from having watched the manual Claude Code sessions
produce it five-plus times. Delegate the review and the tests, not the writing.

What is real here: the CLI surface, the Target resolution, and the fact that the
output validates against `core.types.Diagnosis`. Everything inside `analyze()` is
placeholder.

Build order from here (docs/architecture.md §9):
  1. this file: log -> Diagnosis, deterministic, no LLM      <- Week 2
  2. src/llm/: ModelClient, then log -> LLM -> Diagnosis     <- Week 3
  3. src/retrieval/: retrieved cases feed the diagnosis      <- Month 2
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.types import Component, Diagnosis, Severity, Target


def analyze(log_path: Path, target: Target) -> Diagnosis:
    """Parse a backup/restore log into a structured diagnosis.

    TODO(week-2): replace this placeholder with the real parser.
      - tokenize log lines into (ts, daemon, level, message)
      - build a timeline; find the first error and its precursors
      - classify component from the daemon + message vocabulary
      - collect the specific lines that justify each suspected cause
    Deliberately no LLM in this path: it must be reproducible and testable.
    """
    _ = log_path.read_text(encoding="utf-8", errors="replace")

    return Diagnosis(
        target=target,
        component=Component.UNKNOWN,
        severity=Severity.INFO,
        hypotheses=[],
        recommendation="not implemented — parser is the Week 2 exercise",
        unknowns=["everything: analyze() is a stub"],
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Diagnose a backup/restore failure.")
    p.add_argument("log", type=Path, help="path to the log file")
    p.add_argument("--db", required=True, help="database kind, e.g. yashandb")
    p.add_argument("--version", required=True, help="database version, e.g. 23.x")
    p.add_argument("--platform", default="x86_64")
    p.add_argument("--os", dest="os_name", default="centos")
    args = p.parse_args(argv)

    if not args.log.is_file():
        print(f"no such log file: {args.log}", file=sys.stderr)
        return 2

    # Target is resolved before any reasoning — backup semantics differ radically
    # across engines. See docs/architecture.md §5.5.
    target = Target(
        db_kind=args.db,
        db_version=args.version,
        platform=args.platform,
        os=args.os_name,
    )

    print(analyze(args.log, target).model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
