"""Host-owned execution contracts. Plans contain data and confer no authority."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from eng_harness.errors import HarnessError


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(value: Any) -> str:
    return sha256(canonical(value))


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExecutionError(HarnessError):
    """A reportable execution failure carrying a safe, host-authored reason."""


class Denied(ExecutionError):
    """A policy, authorization, or precondition prevented dispatch."""


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class ExecutionPlan(Contract):
    capability: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    arguments: dict[str, Any]
    device: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")


class CapabilityDescriptor(Contract):
    name: str
    skill: str
    server: str
    effect: Literal["none", "read-only", "additive", "destructive"]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    verification_level: Literal["L0", "L1"] = "L1"


class ToolCall(Contract):
    id: str
    run_id: str
    user: str
    server: str
    tool: str
    device: str | None
    original_arguments_hash: str
    arguments_hash: str
    artifact_hashes: tuple[str, ...]
    schema_hash: str
    taint: tuple[str, ...] = ("plan",)


class PolicyDecision(Contract):
    action: Literal["allow", "deny", "approval"]
    reason: str
    version: str


class ArtifactRef(Contract):
    digest: str
    size: int = Field(ge=0)
    kind: str


class EvidenceRecord(Contract):
    run_id: str
    seq: int
    time: str
    event: str
    data: dict[str, Any]
    prev: str


class DeviceGrant(Contract):
    identity: str
    architecture: Literal["fake-u32"] = "fake-u32"
    max_image_bytes: int = Field(default=256, ge=1, le=4096)
    settle_seconds: float = Field(default=0.025, ge=0, le=1)


class ApprovalGrant(Contract):
    nonce: str
    binding: str
    operator: str
    policy: str
    expires_at: float


class ToolResult(Contract):
    run_id: str
    status: Literal["passed", "denied", "failed", "timeout", "cancelled"]
    audit_head: str
    data: dict[str, Any] = Field(default_factory=dict)
