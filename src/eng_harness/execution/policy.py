"""Exact-call approval and host policy. All grants are in-process and single-use."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from uuid import uuid4

from eng_harness.execution.models import (
    ApprovalGrant,
    CapabilityDescriptor,
    Denied,
    PolicyDecision,
    ToolCall,
    fingerprint,
)

POLICY_REVISION = "phase1-policy/1"


class Policy:
    def __init__(self, allowed: set[str], service: Callable[[], bool] | None = None) -> None:
        self.allowed = frozenset(allowed)
        self._ready = service or (lambda: True)
        self.version = fingerprint({"revision": POLICY_REVISION, "allow": sorted(allowed)})

    def evaluate(self, descriptor: CapabilityDescriptor, call: ToolCall) -> PolicyDecision:
        try:
            ready = self._ready()
        except Exception:
            ready = False
        if ready is not True:
            return PolicyDecision(action="deny", reason="policy unavailable", version=self.version)
        if (
            descriptor.name not in self.allowed
            or call.tool != descriptor.name
            or descriptor.server != call.server
        ):
            return PolicyDecision(
                action="deny", reason="outside tool allowlist", version=self.version
            )
        if descriptor.server == "fake-device" and call.device is None:
            return PolicyDecision(
                action="deny", reason="device identity required", version=self.version
            )
        if descriptor.effect in {"additive", "destructive"}:
            return PolicyDecision(action="approval", reason="state change", version=self.version)
        return PolicyDecision(action="allow", reason="allowlisted simulation", version=self.version)


class Approvals:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, ApprovalGrant] = {}

    def issue(self, call: ToolCall, policy_version: str, operator: str) -> ApprovalGrant:
        grant = ApprovalGrant(
            nonce=uuid4().hex,
            binding=fingerprint(call.model_dump(mode="json")),
            operator=operator,
            policy=policy_version,
            expires_at=self._clock() + 30,
        )
        with self._lock:
            self._pending[grant.nonce] = grant
        return grant

    def consume(self, grant: ApprovalGrant | None, call: ToolCall, policy_version: str) -> None:
        with self._lock:
            if grant is None or self._pending.get(grant.nonce) != grant:
                raise Denied("approval missing, unknown, or already used")
            if (
                grant.policy != policy_version
                or grant.expires_at <= self._clock()
                or grant.binding != fingerprint(call.model_dump(mode="json"))
            ):
                self._pending.pop(grant.nonce, None)
                raise Denied("approval expired or call binding changed")
            self._pending.pop(grant.nonce)

    def revoke(self, grant: ApprovalGrant) -> None:
        with self._lock:
            self._pending.pop(grant.nonce, None)
