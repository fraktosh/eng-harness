"""Content-addressed disk cache: one JSON file per entry."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


class DiskCache:
    """Keys are hashes of everything that affects the value, so entries never go stale
    through edits; the TTL only bounds disk use and model drift.
    """

    def __init__(self, root: Path, ttl_days: float = 30, enabled: bool = True) -> None:
        self._root = root
        self._ttl = ttl_days * 86400
        self._enabled = enabled

    @staticmethod
    def key(**parts: Any) -> str:
        payload = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _path(self, namespace: str, key: str) -> Path:
        return self._root / namespace / key[:2] / f"{key}.json"

    def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        """Return the entry, or None if it is absent, expired, or unreadable."""
        if not self._enabled:
            return None
        path = self._path(namespace, key)
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            fresh = time.time() - entry["created"] <= self._ttl
            value = entry["value"]
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            fresh, value = False, None
        if not fresh or not isinstance(value, dict):
            path.unlink(missing_ok=True)
            return None
        return value

    def put(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        """Write atomically, so a crash or parallel run never leaves half a file."""
        if not self._enabled:
            return
        path = self._path(namespace, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"created": time.time(), "value": value}, handle, ensure_ascii=False)
            os.replace(temp, path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
