"""PostToolUse adapter for Claude Code's model-facing replacement contract."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from eng_harness.compaction.mcp import compact_result
from eng_harness.compaction.text import compact_text

LOG_PROGRAMS = ("ngspice", "iverilog", "verilator", "yosys", "opendss", "pytest")
_SHELL_META = re.compile(r"[|;<>\x26\x60$\r\n#]")
_PROGRAM = re.compile(r"^\s*([a-zA-Z0-9_./+\-]+)(?:\s|$)")


def hook_output(event: Any, *, log_tools: frozenset[str] = frozenset()) -> dict[str, Any] | None:
    if not isinstance(event, dict) or event.get("hook_event_name") != "PostToolUse":
        return None
    name = event.get("tool_name")
    response = event.get("tool_response")
    if not isinstance(name, str):
        return None
    updated: dict[str, Any] | list[Any] | str
    if name == "Bash":
        inputs = event.get("tool_input")
        if not isinstance(response, dict) or not isinstance(inputs, dict):
            return None
        command = inputs.get("command")
        if not isinstance(command, str) or _SHELL_META.search(command):
            return None
        matched = _PROGRAM.match(command)
        if not matched or PurePosixPath(matched[1]).name not in LOG_PROGRAMS:
            return None
        if response.get("interrupted") is not False or response.get("isImage") is not False:
            return None
        if any(response.get(key, 0) != 0 for key in ("exitCode", "exit_code")):
            return None
        stdout = response.get("stdout")
        if not isinstance(stdout, str):
            return None
        text = compact_text(stdout)
        if text == stdout:
            return None
        updated = response | {"stdout": text}
    elif name.startswith("mcp__"):
        if isinstance(response, str):
            updated = compact_text(response, logs=name in log_tools)
            if updated == response:
                return None
        elif isinstance(response, list):
            original_blocks = {"content": response}
            result = compact_result(original_blocks, logs=name in log_tools)
            if result is original_blocks:
                return None
            updated = result["content"]
        else:
            # The documented replacement contract accepts only text or blocks.
            # Leave full result objects to the stdio relay so their metadata is retained.
            return None
    else:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": updated}}
