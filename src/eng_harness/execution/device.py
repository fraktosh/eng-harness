"""An independent, in-memory fake device boundary. No physical interfaces."""

from __future__ import annotations

import asyncio
import time

from pydantic import Field

from eng_harness.execution.hooks import Hooks
from eng_harness.execution.models import (
    ApprovalGrant,
    CapabilityDescriptor,
    Contract,
    Denied,
    DeviceGrant,
    ToolCall,
    fingerprint,
    sha256,
)
from eng_harness.execution.policy import Approvals, Policy

DEVICE_ID = "sim-board-r1-0001"
_IMAGE_HEADER = b"SIM-U32\x00"
IMAGE = _IMAGE_HEADER + b"phase-one-test-fixture"
_IMAGES = {sha256(image): image for image in (IMAGE, _IMAGE_HEADER + bytes(1024))}


class NoArguments(Contract):
    pass


class FlashInput(Contract):
    image_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class FrameInput(Contract):
    frame_code: int = Field(ge=0, le=15)


class DeviceState(Contract):
    image_digest: str | None = None
    resets: int = 0
    frames: int = 0
    last_frame: int | None = None


class FakeDevice:
    def __init__(self, grant: DeviceGrant | None = None) -> None:
        self.grant = grant or DeviceGrant(identity=DEVICE_ID)
        self.lock = asyncio.Lock()
        self.state = DeviceState()
        self._read_after = 0.0

    def image(self, args: Contract) -> bytes | None:
        if not isinstance(args, FlashInput):
            return None
        image = _IMAGES.get(args.image_digest)
        if image is None or sha256(image) != args.image_digest:
            raise Denied("image is outside the built-in artifact allowlist")
        if self.grant.architecture != "fake-u32" or not image.startswith(_IMAGE_HEADER):
            raise Denied("image architecture does not match device")
        if len(image) > self.grant.max_image_bytes:
            raise Denied("image exceeds architecture-specific capacity")
        return image

    async def invoke(
        self,
        descriptor: CapabilityDescriptor,
        call: ToolCall,
        args: Contract,
        policy: Policy,
        approvals: Approvals,
        approval: ApprovalGrant | None,
        hooks: Hooks,
    ) -> tuple[DeviceState, DeviceState]:
        from eng_harness.execution.capabilities import capability

        async with self.lock:
            await hooks.emit(
                "device_event", operation="lock_acquired", identity=self.grant.identity
            )
            # Validate again under the device lock, immediately before the mutation.
            expected = capability(call.tool)
            if (
                call.device != self.grant.identity
                or expected != descriptor
                or call.server != "fake-device"
            ):
                raise Denied("device identity or operation mismatch")
            model = device_inputs()[call.tool].model_validate(args.model_dump(mode="json"))
            if fingerprint(model.model_dump(mode="json")) != call.arguments_hash:
                raise Denied("device arguments changed")
            if fingerprint(descriptor.input_schema) != call.schema_hash:
                raise Denied("device schema changed")
            image = self.image(model)
            hashes = (sha256(image),) if image is not None else ()
            if hashes != call.artifact_hashes:
                raise Denied("device artifact changed")
            decision = policy.evaluate(descriptor, call)
            hooks.evidence.record("device_policy", **decision.model_dump(mode="json"))
            if decision.action == "deny":
                raise Denied(decision.reason)
            if decision.action == "approval" or approval is not None:
                approvals.consume(approval, call, decision.version)
            previous = self.state
            if isinstance(model, FlashInput):
                self.state = self.state.model_copy(update={"image_digest": model.image_digest})
                self._read_after = time.monotonic() + self.grant.settle_seconds
            elif call.tool == "device_erase":
                self.state = self.state.model_copy(update={"image_digest": None})
            elif call.tool == "device_reset":
                self.state = self.state.model_copy(update={"resets": self.state.resets + 1})
            elif isinstance(model, FrameInput):
                self.state = self.state.model_copy(
                    update={"frames": self.state.frames + 1, "last_frame": model.frame_code}
                )
            hooks.evidence.record("device_dispatch", tool=call.tool, identity=self.grant.identity)
            # Delay is recorded after dispatch. A timeout here does not roll the fake mutation back.
            await asyncio.sleep(max(0, self._read_after - time.monotonic()))
            return previous, self.state


def device_inputs() -> dict[str, type[Contract]]:
    return {
        "device_read": NoArguments,
        "device_flash": FlashInput,
        "device_reset": NoArguments,
        "device_erase": NoArguments,
        "device_can_send": FrameInput,
    }
