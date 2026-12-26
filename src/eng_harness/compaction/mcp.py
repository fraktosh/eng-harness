"""Model-facing MCP compaction. Protocol and structured results stay intact."""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from typing import Any

from eng_harness.compaction.text import MAX_BYTES, compact_text, parse_json, smaller

_MAX_PENDING = 1024


def compact_result(result: Any, *, logs: bool = False) -> Any:
    if not isinstance(result, dict) or result.get("isError", False) is not False:
        return result
    content = result.get("content")
    if not isinstance(content, list):
        return result
    updated: list[Any] = []
    changed = False
    for block in content:
        if (
            isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ):
            text = compact_text(block["text"], logs=logs)
            if text != block["text"]:
                changed = True
                block = block | {"text": text}
        updated.append(block)
    return result | {"content": updated} if changed else result


def _request_id(value: Any) -> int | str | None:
    if isinstance(value, bool) or (isinstance(value, str) and len(value) > 256):
        return None
    return value if isinstance(value, int | str) else None


class MCPFrames:
    """Track client requests so only matching successful tools/call replies are eligible."""

    def __init__(self, log_tools: frozenset[str] = frozenset()) -> None:
        self._log_tools = log_tools
        self._pending: OrderedDict[int | str, str] = OrderedDict()
        self._lock = threading.Lock()

    def observe(self, raw: bytes) -> None:
        if len(raw) > MAX_BYTES:
            return
        try:
            request = parse_json(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return
        method = request.get("method")
        params = request.get("params")
        if method == "notifications/cancelled" and isinstance(params, dict):
            cancelled = _request_id(params.get("requestId"))
            if cancelled is not None:
                with self._lock:
                    self._pending.pop(cancelled, None)
        identifier = _request_id(request.get("id"))
        if identifier is None or not isinstance(method, str):
            return
        with self._lock:
            self._pending.pop(identifier, None)
            if (
                method == "tools/call"
                and isinstance(params, dict)
                and isinstance(params.get("name"), str)
                and len(params["name"]) <= 256
            ):
                self._pending[identifier] = params["name"]
                if len(self._pending) > _MAX_PENDING:
                    self._pending.popitem(last=False)

    def response(self, raw: bytes) -> bytes:
        with self._lock:
            if not self._pending:
                return raw
        if len(raw) > MAX_BYTES:
            return raw
        try:
            response = parse_json(raw)
            if (
                not isinstance(response, dict)
                or response.get("jsonrpc") != "2.0"
                or "method" in response
            ):
                return raw
            identifier = _request_id(response.get("id"))
            if identifier is None:
                return raw
            with self._lock:
                name = self._pending.pop(identifier, None)
            if name is None or "error" in response or "result" not in response:
                return raw
            result = compact_result(response["result"], logs=name in self._log_tools)
            if result is response["result"]:
                return raw
            # Prove reserialization did not round any protocol number before updating the text.
            options: dict[str, Any] = {
                "ensure_ascii": False,
                "separators": (",", ":"),
                "allow_nan": False,
            }
            original_encoding = json.dumps(response, **options)
            if parse_json(original_encoding, precise=True) != parse_json(raw, precise=True):
                return raw
            candidate = json.dumps(response | {"result": result}, **options) + "\n"
            return smaller(raw.decode("utf-8"), candidate).encode("utf-8")
        except (ValueError, TypeError, RecursionError, UnicodeError, ArithmeticError):
            return raw
