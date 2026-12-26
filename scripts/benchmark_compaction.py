#!/usr/bin/env python3
"""Compare raw and compacted synthetic tool outputs with the project's tokenizer."""

from __future__ import annotations

import json

from eng_harness.compaction.mcp import compact_result
from eng_harness.compaction.text import compact_text
from eng_harness.core.tokens import TokenCounter


def main() -> None:
    counter = TokenCounter()
    terminal = (
        "Starting the generated verification build\n"
        + "Collecting generated compiler diagnostics and recording simulator status\n" * 72
        + "warning: hold margin is -0.112 ns\n"
        + "result: 24 checks passed\n"
    )
    stats = [{"cycle": i, "count": i % 8, "valid": True} for i in range(80)]
    mcp = {
        "content": [{"type": "text", "text": json.dumps({"cycles": stats}, indent=4)}],
        "structuredContent": {"cycles": stats},
        "isError": False,
    }
    plain = "result: no work to run\n"
    cases = {
        "Terminal build log": (terminal, compact_text(terminal)),
        "MCP result including full structured data": (
            json.dumps(mcp, separators=(",", ":")),
            json.dumps(compact_result(mcp), separators=(",", ":")),
        ),
        "Short terminal output": (plain, compact_text(plain)),
    }
    kind = "exact o200k_base" if counter.exact else "estimated"
    print(f"Synthetic tool outputs, {kind} tokens")
    print("| Case | Raw tokens | Compact tokens | Saved |")
    print("|---|---:|---:|---:|")
    for label, (raw, compact) in cases.items():
        before, after = counter.count(raw), counter.count(compact)
        print(f"| {label} | {before} | {after} | {1 - after / before:.1%} |")


if __name__ == "__main__":
    main()
