"""Content-addressed run artifacts and a sealed, append-only-by-interface SQLite audit."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from eng_harness.execution.models import (
    ArtifactRef,
    EvidenceRecord,
    ExecutionError,
    canonical,
    sha256,
    utcnow,
)

ZERO = "0" * 64
MAX_ARTIFACT = 256 * 1024
_RUN = re.compile(r"[a-f0-9]{32}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _atomic(path: Path, data: bytes) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Evidence:
    def __init__(self, root: Path, run_id: str, *, create: bool = False) -> None:
        if not _RUN.fullmatch(run_id):
            raise ExecutionError("invalid run ID")
        self.run_id = run_id
        self.path = root / run_id
        self.artifacts = self.path / "objects"
        self.db = self.path / "audit.sqlite"
        self.seal = self.path / "seal.json"
        if create:
            self.path.mkdir(parents=True, mode=0o700, exist_ok=False)
            self.artifacts.mkdir(mode=0o700)
            with self._open() as db:
                db.execute(
                    "CREATE TABLE entries(seq INTEGER PRIMARY KEY, body BLOB NOT NULL, "
                    "digest TEXT NOT NULL UNIQUE)"
                )
        elif (
            not self.path.is_dir()
            or self.path.is_symlink()
            or self.artifacts.is_symlink()
            or not self.db.is_file()
            or self.db.is_symlink()
            or self.seal.is_symlink()
        ):
            raise ExecutionError("evidence run missing or invalid")

    @contextmanager
    def _open(self, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        location = self.db.resolve().as_uri() + "?mode=ro" if readonly else str(self.db)
        db = sqlite3.connect(location, uri=readonly)
        try:
            with db:
                yield db
        finally:
            db.close()

    def record(self, event: str, **data: Any) -> str:
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.seal.exists():
                raise ExecutionError("evidence run is sealed")
            last = db.execute(
                "SELECT seq, digest FROM entries ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq, prev = last if last else (0, ZERO)
            record = EvidenceRecord(
                run_id=self.run_id, seq=seq + 1, time=utcnow(), event=event, data=data, prev=prev
            )
            body = canonical(record.model_dump(mode="json"))
            digest = sha256(body)
            db.execute("INSERT INTO entries VALUES (?, ?, ?)", (seq + 1, body, digest))
        return digest

    def artifact(self, kind: str, data: bytes) -> ArtifactRef:
        if len(data) > MAX_ARTIFACT:
            raise ExecutionError("artifact size exceeds limit")
        ref = ArtifactRef(digest=sha256(data), size=len(data), kind=kind)
        target = self.artifacts / ref.digest
        if target.is_symlink():
            raise ExecutionError("invalid artifact path")
        if not target.exists():
            _atomic(target, data)
        if self._read_artifact(ref) != data:
            raise ExecutionError("artifact content mismatch")
        self.record("artifact_creation", artifact=ref.model_dump(mode="json"))
        return ref

    def close(self, status: str) -> str:
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.seal.exists():
                raise ExecutionError("evidence run is sealed")
            last = db.execute(
                "SELECT seq, digest FROM entries ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if last is None:
                raise ExecutionError("empty evidence run")
            seq, head = last
            _atomic(
                self.seal,
                canonical(
                    {
                        "version": 1,
                        "run_id": self.run_id,
                        "count": seq,
                        "head": head,
                        "status": status,
                    }
                ),
            )
        return str(head)

    def _read_artifact(self, ref: ArtifactRef) -> bytes:
        if not _DIGEST.fullmatch(ref.digest):
            raise ExecutionError("invalid artifact digest")
        path = self.artifacts / ref.digest
        if path.is_symlink() or not path.is_file() or path.stat().st_size != ref.size:
            raise ExecutionError("missing or modified evidence artifact")
        if ref.size > MAX_ARTIFACT:
            raise ExecutionError("evidence artifact exceeds limit")
        with path.open("rb") as handle:
            data = handle.read(MAX_ARTIFACT + 1)
        if sha256(data) != ref.digest:
            raise ExecutionError("modified evidence artifact")
        return data

    def verify(self, expected_head: str | None = None) -> dict[str, Any]:
        try:
            seal = json.loads(self.seal.read_bytes())
            records: list[dict[str, Any]] = []
            prev = ZERO
            with self._open(readonly=True) as db:
                rows = db.execute("SELECT seq, body, digest FROM entries ORDER BY seq")
                for index, (seq, raw, digest) in enumerate(rows, 1):
                    record = EvidenceRecord.model_validate_json(raw)
                    if (
                        seq != index
                        or record.seq != index
                        or record.run_id != self.run_id
                        or record.prev != prev
                        or sha256(raw) != digest
                    ):
                        raise ExecutionError("audit chain mismatch")
                    if record.event == "artifact_creation":
                        self._read_artifact(ArtifactRef.model_validate(record.data["artifact"]))
                    prev = digest
                    records.append(record.model_dump(mode="json") | {"digest": digest})
            end = records[-1]
            if (
                seal["version"] != 1
                or seal["run_id"] != self.run_id
                or seal["head"] != prev
                or seal["count"] != len(records)
                or end["event"] != "session_end"
                or end["data"]["status"] != seal["status"]
                or (expected_head is not None and prev != expected_head)
            ):
                raise ExecutionError("evidence seal mismatch")
            return {"seal": seal, "records": records}
        except (OSError, ValueError, KeyError, IndexError, TypeError, sqlite3.Error) as exc:
            raise ExecutionError("invalid or incomplete evidence bundle") from exc
