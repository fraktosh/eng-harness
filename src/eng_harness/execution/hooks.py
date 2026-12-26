"""Deterministic host events. MCP server content never registers a hook."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal

from eng_harness.execution.evidence import Evidence
from eng_harness.execution.models import Denied, fingerprint

EventName = Literal[
    "session_start",
    "session_end",
    "user_prompt",
    "server_initialized",
    "capability_discovery",
    "tool_list_changed",
    "before_tool",
    "approval_request",
    "approval_resolution",
    "after_tool",
    "tool_error",
    "tool_timeout",
    "tool_cancelled",
    "elicitation_request",
    "elicitation_response",
    "resource_access",
    "artifact_creation",
    "verification_success",
    "verification_failure",
    "device_event",
    "policy_update",
]
_ACTIVE = ContextVar("inside_execution_hook", default=False)


@dataclass(frozen=True)
class HookEvent:
    name: EventName
    metadata: dict[str, Any]
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class HookReply:
    action: Literal["allow", "deny", "approval", "transform"] = "allow"
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class Hook:
    name: str
    event: EventName
    handle: Callable[[HookEvent], Awaitable[HookReply | None]]
    priority: int = 0
    blocking: bool = True
    timeout: float = 0.25


class Hooks:
    def __init__(self, evidence: Evidence, hooks: Sequence[Hook] = ()) -> None:
        self.evidence = evidence
        self.hooks = sorted(hooks, key=lambda hook: hook.priority)

    async def emit(
        self,
        name: EventName,
        *,
        arguments: dict[str, Any] | None = None,
        revalidate: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        record: bool = True,
        **metadata: Any,
    ) -> tuple[dict[str, Any] | None, bool]:
        if _ACTIVE.get():
            raise Denied("recursive hook dispatch")
        token = _ACTIVE.set(True)
        try:
            if record:
                self.evidence.record(name, **metadata)
            return await self._dispatch(name, metadata, arguments, revalidate)
        finally:
            _ACTIVE.reset(token)

    async def _dispatch(
        self,
        name: EventName,
        metadata: dict[str, Any],
        arguments: dict[str, Any] | None,
        revalidate: Callable[[dict[str, Any]], dict[str, Any]] | None,
    ) -> tuple[dict[str, Any] | None, bool]:
        approval = False
        for hook in self.hooks:
            if hook.event != name:
                continue
            before = fingerprint(arguments) if arguments is not None else None
            try:
                # Only a trusted, blocking pre-tool handler sees arguments or can propose changes.
                visible = deepcopy(arguments) if hook.blocking else None
                reply = await asyncio.wait_for(
                    hook.handle(HookEvent(name, deepcopy(metadata), visible)), hook.timeout
                )
                action = reply.action if reply else "allow"
                self.evidence.record("hook_decision", hook=hook.name, stage=name, action=action)
                if not hook.blocking or name != "before_tool" or reply is None:
                    continue
                if action == "deny":
                    raise Denied("a before-tool hook denied the call")
                if action == "approval":
                    approval = True
                if action == "transform":
                    if revalidate is None or reply.arguments is None:
                        raise Denied("hook transformation has no validated arguments")
                    after = fingerprint(reply.arguments)
                    self.evidence.record("argument_transformation", original=before, proposed=after)
                    arguments = revalidate(reply.arguments)
            except Denied:
                if hook.blocking:
                    raise
                self.evidence.record("hook_error", hook=hook.name, stage=name, error="denied")
            except asyncio.TimeoutError as exc:
                self.evidence.record("hook_error", hook=hook.name, stage=name, error="timeout")
                if hook.blocking:
                    raise Denied("blocking hook timed out") from exc
            except Exception as exc:
                self.evidence.record(
                    "hook_error", hook=hook.name, stage=name, error="handler_failure"
                )
                if hook.blocking:
                    raise Denied("blocking hook failed") from exc
        return arguments, approval
