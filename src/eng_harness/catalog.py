"""Machine-readable EECS baseline and coverage validation."""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from eng_harness.errors import DomainError
from eng_harness.execution.models import Contract
from eng_harness.registry import Registry

Status = Literal[
    "verified-existing",
    "wrapper-available",
    "implemented",
    "simulated-only",
    "planned",
    "unsupported",
    "unverified",
    "rejected",
]

# Rejection can be reconsidered via a planned, reviewed change, never promoted directly.
_TRANSITIONS: dict[Status, set[Status]] = {
    "unverified": {"verified-existing", "wrapper-available", "planned", "unsupported", "rejected"},
    "verified-existing": {"unverified", "wrapper-available", "planned", "unsupported", "rejected"},
    "wrapper-available": {"verified-existing", "unverified", "planned", "unsupported", "rejected"},
    "planned": {"implemented", "simulated-only", "unverified", "unsupported", "rejected"},
    "unsupported": {"planned", "unverified", "rejected"},
    "rejected": {"planned", "unsupported"},
    "implemented": {"simulated-only", "planned", "unsupported", "rejected"},
    "simulated-only": {"implemented", "planned", "unsupported", "rejected"},
}
_TEST = re.compile(r"tests/[a-zA-Z0-9_]+\.py::test_[a-zA-Z0-9_]+")


class Source(Contract):
    url: str
    relation: str
    source_version: str | None
    commit: str | None
    license: str | None
    accessed: str


class Entry(Contract):
    id: int
    name: str
    category: Literal["skill", "steering", "hook"]
    original_claim: str
    original_claim_verification: Literal["unverified", "partial-primary-source"]
    sources: list[str]
    last_verified: str | None
    status: Status
    reason: str
    skills: list[str]
    verification_level: Literal["L0", "L1"] | None
    disposition: str
    implementation: str | None
    evidence: list[str]
    side_effect: (
        Literal["none", "read-only", "additive", "destructive", "physical", "irreversible"] | None
    )
    applicability: str
    license: str | None
    maintenance: str | None
    platforms: list[str]
    architectures: list[str]
    dependencies: list[str]
    credentials: str | None
    network: str | None
    input_schema: str | None
    output_schema: str | None
    policy: list[str]
    events: list[str]
    known_gaps: list[str]
    security_concerns: list[str]


class Catalog(Contract):
    schema_version: Literal[1]
    catalog_version: str
    mcp_version: Literal["2025-11-25"]
    sources: dict[str, Source]
    records: dict[str, Entry]

    def validate_records(self, registry: Registry, previous: Catalog | None = None) -> None:
        required = {str(i) for i in range(1, 101)}
        if self.records.keys() != required:
            raise DomainError(
                f"catalog ID coverage: missing {sorted(required - self.records.keys())}, "
                f"extra {sorted(self.records.keys() - required)}"
            )
        if previous is not None and previous.records.keys() != required:
            raise DomainError("previous catalog must contain exactly IDs 1–100")
        domain = registry.get("eecs").manifest
        for key, record in self.records.items():
            expected = "skill" if record.id <= 40 else "steering" if record.id <= 70 else "hook"
            if key != str(record.id) or record.category != expected:
                raise DomainError(f"catalog {key}: ID or category mismatch")
            if not record.reason.strip() or not record.disposition.strip() or not record.known_gaps:
                raise DomainError(f"catalog {key}: missing disposition or gaps")
            if not record.skills or any(domain.skill(skill) is None for skill in record.skills):
                raise DomainError(f"catalog {key}: missing or unknown EECS skill")
            if set(record.sources) - self.sources.keys():
                raise DomainError(f"catalog {key}: unknown source reference")
            if record.status in {"verified-existing", "wrapper-available"} and not (
                record.sources and record.last_verified
            ):
                raise DomainError(f"catalog {key}: verified existence requires a primary source")
            if record.status in {"implemented", "simulated-only"} and not (
                record.implementation
                and record.verification_level
                and record.evidence
                and all(_TEST.fullmatch(test) for test in record.evidence)
            ):
                raise DomainError(f"catalog {key}: implementation requires reproducible tests")
            if record.status == "simulated-only" and record.verification_level != "L1":
                raise DomainError(f"catalog {key}: simulation requires L1 evidence")
            if previous is not None:
                old = previous.records[key].status
                if record.status != old and record.status not in _TRANSITIONS[old]:
                    raise DomainError(
                        f"catalog {key}: unsupported status transition {old} → {record.status}"
                    )

    def validate_test_sources(self, repo: Path) -> None:
        known: dict[str, set[str]] = {}
        for record in self.records.values():
            for evidence in record.evidence:
                if _TEST.fullmatch(evidence) is None:
                    raise DomainError(f"catalog {record.id}: invalid test reference")
                filename, name = evidence.split("::", 1)
                if filename not in known:
                    try:
                        tree = ast.parse((repo / filename).read_text(encoding="utf-8"))
                    except (OSError, SyntaxError) as exc:
                        raise DomainError(
                            f"catalog test file missing or invalid: {filename}"
                        ) from exc
                    known[filename] = {
                        node.name
                        for node in tree.body
                        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                    }
                if name not in known[filename]:
                    raise DomainError(f"catalog {record.id}: no test {evidence}")

    def report(self) -> str:
        counts = Counter(record.status for record in self.records.values())
        lines = [
            "# EECS catalog coverage",
            "",
            f"Catalog {self.catalog_version} targets MCP {self.mcp_version}.",
            "",
            "Sources describe external components. Test references are local Phase 1 evidence.",
            "",
            "Partial implementations and unverified claim details are described per row.",
            "",
        ]
        lines.extend(f"- {status} · {counts[status]}" for status in sorted(counts))
        lines.extend(["", "| ID | Entry | Status | Disposition |", "|---|---|---|---|"])
        for record in sorted(self.records.values(), key=lambda entry: entry.id):
            refs = " ".join(f"[{key}]({self.sources[key].url})" for key in record.sources)
            text = f"{record.reason} {refs}".strip().replace("|", "\\|")
            lines.append(f"| {record.id} | {record.name} | {record.status} | {text} |")
        return "\n".join(lines) + "\n"


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in pairs:
        if key in values:
            raise DomainError(f"duplicate catalog key {key!r}")
        values[key] = value
    return values


def load_catalog(path: Path | None = None) -> Catalog:
    source = path or files("eng_harness").joinpath("data").joinpath("eecs-catalog.json")
    try:
        return Catalog.model_validate(
            json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        )
    except (OSError, ValueError, ValidationError) as exc:
        raise DomainError(f"invalid EECS catalog: {exc}") from exc
