#!/usr/bin/env python3
"""Validate domain folders: YAML schema, duplicate triggers, token caps.

Usage: python scripts/validate_domains.py [DOMAINS_DIR]
Exits 1 if any check fails.
"""

from __future__ import annotations

import sys
from pathlib import Path

from eng_harness.catalog import load_catalog
from eng_harness.core.tokens import TokenCounter
from eng_harness.errors import DomainError
from eng_harness.registry import Registry
from eng_harness.validation import validate


def main() -> int:
    default = Path(__file__).resolve().parents[1] / "domains"
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else default
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 1
    counter = TokenCounter()
    report = validate(root, counter)
    if root.resolve() == default and not report.errors:
        try:
            catalog = load_catalog()
            catalog.validate_records(Registry([root]))
            catalog.validate_test_sources(default.parent)
        except DomainError as exc:
            report.errors.append(str(exc))
    if not counter.exact:
        print("warning: tokenizer unavailable; token counts are estimates", file=sys.stderr)
    for domain_id, sizes in report.footprints.items():
        total = sizes.primitives + sum(sizes.skills.values()) + sum(sizes.schemas.values())
        print(f"{domain_id}: primitives {sizes.primitives}, all files {total} tokens")
    for error in report.errors:
        print(f"error: {error}", file=sys.stderr)
    print(f"{len(report.errors)} error(s)")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
