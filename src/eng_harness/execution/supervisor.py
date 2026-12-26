"""Plan validation, policy, dispatch, verification and evidence for Phase 1."""

from __future__ import annotations

import asyncio
import platform
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict
from typing import Any, Literal
from uuid import uuid4

from pydantic import ValidationError

from eng_harness import __version__
from eng_harness.config import ExecutionConfig
from eng_harness.execution.capabilities import INPUTS, capability
from eng_harness.execution.device import DeviceState, FakeDevice, FlashInput, FrameInput
from eng_harness.execution.evidence import Evidence
from eng_harness.execution.hooks import Hook, Hooks
from eng_harness.execution.models import (
    ApprovalGrant,
    CapabilityDescriptor,
    Contract,
    Denied,
    ExecutionError,
    ExecutionPlan,
    ToolCall,
    ToolResult,
    canonical,
    fingerprint,
    sha256,
)
from eng_harness.execution.policy import Approvals, Policy
from eng_harness.execution.spice import SIMULATOR, SpiceInput, parse, simulate, verify
from eng_harness.registry import Registry

Confirm = Callable[[ToolCall, dict[str, Any]], Awaitable[bool]]


class Supervisor:
    def __init__(
        self,
        settings: ExecutionConfig,
        registry: Registry,
        *,
        hooks: Sequence[Hook] = (),
        device: FakeDevice | None = None,
        service: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.hooks = hooks
        self.device = device or FakeDevice()
        self.policy = Policy(settings.allow, service)
        self.approvals = Approvals()

    async def run(
        self,
        plan: ExecutionPlan,
        *,
        user: str,
        confirm: Confirm | None = None,
        prompt: str = "",
        context_hashes: tuple[str, ...] = (),
    ) -> ToolResult:
        if not self.settings.enabled:
            raise Denied("execution is disabled in configuration")
        run_id = uuid4().hex
        actor = sha256(user.encode())
        evidence = Evidence(self.settings.evidence_dir, run_id, create=True)
        hooks = Hooks(evidence, self.hooks)
        status: Literal["passed", "denied", "failed", "timeout", "cancelled"] = "failed"
        output: dict[str, Any] = {}
        try:
            await hooks.emit(
                "session_start",
                actor=actor,
                harness=__version__,
                python=platform.python_version(),
                platform=platform.system(),
                architecture=platform.machine(),
                mode="simulation",
                model=None,
                provider=None,
                context_hashes=context_hashes,
            )
            await hooks.emit("user_prompt", digest=sha256(prompt.encode()), taint="user")
            await hooks.emit("policy_update", version=self.policy.version)
            output = await self._execute(plan, actor, hooks, confirm)
            status = "passed"
        except Denied as exc:
            status = "denied"
            evidence.record("tool_error", disposition=status, reason=str(exc))
        except asyncio.TimeoutError:
            status = "timeout"
            evidence.record("tool_timeout", possible_dispatch=True)
        except asyncio.CancelledError:
            status = "cancelled"
            evidence.record("tool_cancelled", possible_dispatch=True)
            raise
        except ExecutionError as exc:
            evidence.record("tool_error", disposition=status, reason=str(exc))
        except Exception as exc:
            evidence.record("tool_error", disposition=status, type=type(exc).__name__)
        finally:
            try:
                await hooks.emit("session_end", status=status, record=False)
            except ExecutionError:
                status = "failed"
            evidence.record("session_end", status=status)
            head = evidence.close(status)
        return ToolResult(run_id=run_id, status=status, audit_head=head, data=output)

    async def _execute(
        self, plan: ExecutionPlan, actor: str, hooks: Hooks, confirm: Confirm | None
    ) -> dict[str, Any]:
        descriptor = capability(plan.capability)
        skill = self.registry.get("eecs").skill(descriptor.skill)
        schema = fingerprint(descriptor.input_schema)
        original = fingerprint(plan.arguments)
        hooks.evidence.record(
            "selected_plan",
            tool=descriptor.name,
            descriptor=fingerprint(descriptor.model_dump(mode="json")),
            skill=f"eecs/{descriptor.skill}",
            skill_hash=sha256(skill.encode()),
            original_arguments_hash=original,
            input_schema=schema,
            output_schema=fingerprint(descriptor.output_schema),
            transport=self.settings.transport,
        )
        call_id = uuid4().hex
        if (descriptor.server == "fake-device" and plan.device != self.device.grant.identity) or (
            descriptor.server != "fake-device" and plan.device is not None
        ):
            raise Denied("device identity or scope mismatch")

        def validate(raw: dict[str, Any]) -> Contract:
            try:
                return INPUTS[descriptor.name].model_validate(raw)
            except ValidationError as exc:
                raise Denied("input schema validation failed") from exc

        def bind(args: Contract) -> ToolCall:
            image = self.device.image(args)
            call = ToolCall(
                id=call_id,
                run_id=hooks.evidence.run_id,
                user=actor,
                server=descriptor.server,
                tool=descriptor.name,
                device=plan.device,
                original_arguments_hash=original,
                arguments_hash=fingerprint(args.model_dump(mode="json")),
                artifact_hashes=(sha256(image),) if image is not None else (),
                schema_hash=schema,
                taint=("plan", "user"),
            )
            return call

        def check(call: ToolCall) -> bool:
            decision = self.policy.evaluate(descriptor, call)
            hooks.evidence.record(
                "policy_decision", call_id=call.id, **decision.model_dump(mode="json")
            )
            if decision.action == "deny":
                raise Denied(decision.reason)
            return decision.action == "approval"

        def revalidate(proposed: dict[str, Any]) -> dict[str, Any]:
            validated = validate(proposed)
            check(bind(validated))
            return validated.model_dump(mode="json")

        args = validate(plan.arguments)
        normalized = args.model_dump(mode="json")
        initial = bind(args)
        check(initial)
        transformed, force_approval = await hooks.emit(
            "before_tool",
            call_id=call_id,
            tool=descriptor.name,
            arguments=normalized,
            revalidate=revalidate,
            argument_names=sorted(normalized),
            taint=initial.taint,
        )
        args = validate(transformed if transformed is not None else normalized)
        call = bind(args)
        needs_approval = check(call) or force_approval
        hooks.evidence.record("validated_call", **call.model_dump(mode="json"))
        grant: ApprovalGrant | None = None
        if needs_approval:
            grant = await self._approve(call, args, hooks, confirm)
        try:
            # Recheck policy after any hooks and approval callbacks.
            if check(call) and grant is None:
                raise Denied("current policy requires approval")
            result = await asyncio.wait_for(
                self._dispatch(descriptor, args, call, grant, hooks), self.settings.timeout_seconds
            )
        finally:
            if grant is not None:
                self.approvals.revoke(grant)
        return result

    async def _approve(
        self, call: ToolCall, args: Contract, hooks: Hooks, confirm: Confirm | None
    ) -> ApprovalGrant:
        await hooks.emit(
            "approval_request", call_id=call.id, binding=fingerprint(call.model_dump(mode="json"))
        )
        try:
            accepted = confirm is not None and await confirm(call, args.model_dump(mode="json"))
        except Exception:
            accepted = False
        if accepted is not True:
            await hooks.emit("approval_resolution", call_id=call.id, action="decline")
            raise Denied("exact-call operator approval missing")
        grant = self.approvals.issue(call, self.policy.version, call.user)
        try:
            await hooks.emit(
                "approval_resolution",
                call_id=call.id,
                action="grant",
                expires=grant.expires_at,
                binding=grant.binding,
                operator=grant.operator,
                policy=grant.policy,
                nonce_hash=sha256(grant.nonce.encode()),
            )
        except BaseException:
            self.approvals.revoke(grant)
            raise
        return grant

    async def _artifact(self, hooks: Hooks, kind: str, raw: bytes) -> None:
        artifact = hooks.evidence.artifact(kind, raw)
        await hooks.emit(
            "artifact_creation", record=False, artifact=artifact.model_dump(mode="json")
        )

    async def _dispatch(
        self,
        descriptor: CapabilityDescriptor,
        args: Contract,
        call: ToolCall,
        grant: ApprovalGrant | None,
        hooks: Hooks,
    ) -> dict[str, Any]:
        if isinstance(args, SpiceInput):

            def authorize() -> None:
                decision = self.policy.evaluate(descriptor, call)
                hooks.evidence.record(
                    "dispatch_policy", call_id=call.id, **decision.model_dump(mode="json")
                )
                if decision.action == "deny":
                    raise Denied(decision.reason)
                if decision.action == "approval" or grant is not None:
                    self.approvals.consume(grant, call, decision.version)

            return await self._spice(args, hooks, call.id, authorize)
        image = self.device.image(args)
        if image is not None:
            await self._artifact(hooks, "fake-device-image", image)
        previous, result = await self.device.invoke(
            descriptor, call, args, self.policy, self.approvals, grant, hooks
        )
        await hooks.emit("after_tool", call_id=call.id, taint="tool-result")
        output = DeviceState.model_validate(result).model_dump(mode="json")
        await self._artifact(hooks, "fake-device-result", canonical(output))
        expected = previous.model_dump(mode="json")
        if isinstance(args, FlashInput):
            expected["image_digest"] = args.image_digest
        elif isinstance(args, FrameInput):
            expected.update(frames=previous.frames + 1, last_frame=args.frame_code)
        elif call.tool == "device_reset":
            expected["resets"] = previous.resets + 1
        elif call.tool == "device_erase":
            expected["image_digest"] = None
        await self._gate(hooks, output == expected, oracle="expected fake device state transition")
        return output

    async def _spice(
        self, args: SpiceInput, hooks: Hooks, call_id: str, authorize: Callable[[], None]
    ) -> dict[str, Any]:
        await self._artifact(hooks, "spice-plan", canonical(args.model_dump(mode="json")))
        await self._artifact(hooks, "spice-netlist", args.netlist())
        transport = self.settings.transport
        hooks.evidence.record("simulator", software=SIMULATOR, transport=transport)
        if transport == "direct":
            authorize()
            wire = await simulate(args)
        else:
            from eng_harness.execution.mcp_client import MCPClient

            endpoint = self.settings.endpoint if transport == "http" else None
            if transport == "http" and endpoint is None:
                raise Denied("MCP HTTP needs an explicit loopback endpoint")
            wire = await MCPClient(hooks, self.settings.timeout_seconds / 2, endpoint).run(
                args, authorize
            )
        await hooks.emit("after_tool", call_id=call_id, taint="tool-result")
        hooks.evidence.record(
            "simulator_exit",
            exit_code=wire.exit_code,
            stdout_hash=sha256(wire.stdout.encode()),
            stderr_hash=sha256(wire.stderr.encode()),
            taint="simulation-output",
        )
        # Preserve raw text from the fixed local worker. Store only digests of remote text.
        if transport == "direct":
            await self._artifact(hooks, "simulator-stdout", wire.stdout.encode())
            await self._artifact(hooks, "simulator-stderr", wire.stderr.encode())
        try:
            result = parse(wire)
        except ExecutionError:
            await hooks.emit("verification_failure", oracle="structured simulation output")
            raise
        await self._artifact(hooks, "spice-waveform", canonical(result.model_dump(mode="json")))
        verdict = verify(args, result)
        await self._gate(hooks, verdict.accepted, oracle="closed-form RC step", **asdict(verdict))
        return {"final_v": result.final_v, "expected_v": verdict.expected_v, "level": "L1"}

    @staticmethod
    async def _gate(hooks: Hooks, passed: bool, **metadata: Any) -> None:
        await hooks.emit("verification_success" if passed else "verification_failure", **metadata)
        if not passed:
            raise ExecutionError("semantic verification failed")
