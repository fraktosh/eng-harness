"""Conservative display compaction shared by terminal and MCP adapters."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from itertools import groupby
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MIN_SAVING = 32
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SIGNAL = re.compile(
    r"\b(?:assert(?:ion)?|checksum|critical|denied|diverg\w*|error\w*|exception|fail\w*|"
    r"fatal|loss|nonconverg\w*|overrun|pass\w*|result\w*|summary|timeout|traceback|"
    r"unstable|violat\w*|warn\w*)\b",
    re.IGNORECASE,
)
_JSON_WS = re.compile(r'"(?:[^"\\]|\\.)*"|[ \t\n\r]+')
_PROGRESS = re.compile(r"^\s*\.+\s+\[\s*\d{1,3}%\]\s*$")
_SGR = re.compile(r"\x1b\[[0-9;:]*m")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _invalid_constant(constant: str) -> Any:
    raise ValueError(f"unsupported JSON constant {constant}")


def parse_json(value: str | bytes, *, precise: bool = False) -> Any:
    if precise:
        return json.loads(
            value, object_pairs_hook=_pairs, parse_constant=_invalid_constant, parse_float=Decimal
        )
    return json.loads(value, object_pairs_hook=_pairs, parse_constant=_invalid_constant)


def smaller(original: str, candidate: str) -> str:
    if len(original.encode("utf-8")) - len(candidate.encode("utf-8")) >= MIN_SAVING:
        return candidate
    return original


def _json_text(text: str) -> str | None:
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        parse_json(text, precise=True)
    except (ValueError, RecursionError):
        # A malformed or mixed JSON stream may be useful verbatim.
        return text
    # Remove whitespace outside strings. Keep ordering, escapes and number lexemes byte-exact.
    return _JSON_WS.sub(lambda match: match[0] if match[0].startswith('"') else "", text)


def compact_text(text: str, *, logs: bool = True) -> str:
    """Keep complete JSON values, or fold repeats and dots-only terminal progress."""
    if not text or len(text) > MAX_BYTES:
        return text
    if "\r" in text:
        # Windows line endings are safe to fold; a lone "\r" redraws a line, so leave it alone.
        if not text.count("\r") == text.count("\n") == text.count("\r\n"):
            return text
        unix = text.replace("\r\n", "\n")
        compact = compact_text(unix, logs=logs)
        return text if compact == unix else compact.replace("\n", "\r\n")
    try:
        if not MIN_SAVING < len(text.encode("utf-8")) <= MAX_BYTES:
            return text
        display = _SGR.sub("", text) if logs else text
        if _CONTROL.search(display):
            return text
        parsed = _json_text(display)
        if parsed is not None:
            return smaller(text, parsed)
        if not logs:
            return text

        lines = display.splitlines(keepends=True)
        output: list[str] = []
        for progress, group in groupby(lines, lambda line: _PROGRESS.fullmatch(line) is not None):
            run = list(group)
            if progress:
                if len(run) <= 2:
                    output.extend(run)
                else:
                    output.extend(
                        (run[0], f"[{len(run) - 2} intermediate progress lines]\n", run[-1])
                    )
                continue
            for line, copies in groupby(run):
                count = sum(1 for _ in copies)
                if count > 2 and line.strip() and line.endswith("\n") and not _SIGNAL.search(line):
                    summary = f"{line}[previous line repeated {count - 1} more times]\n"
                    if len(summary) < len(line) * count:
                        output.append(summary)
                        continue
                output.extend([line] * count)
        return smaller(text, "".join(output))
    except (ArithmeticError, UnicodeError, RecursionError, ValueError):
        return text
