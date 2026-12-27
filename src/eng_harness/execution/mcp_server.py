"""Bundled sandboxed RC simulator over MCP, using stdio or loopback HTTP."""

from __future__ import annotations

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyUrl
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from eng_harness.execution.capabilities import capability
from eng_harness.execution.mcp_client import RESOURCE
from eng_harness.execution.spice import SIMULATOR, SpiceInput, simulate

server = Server("eng-harness-rc", version=SIMULATOR)


@server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
async def list_tools() -> list[types.Tool]:
    spec = capability("spice_rc")
    return [
        types.Tool(
            name=spec.name,
            description="Numerically simulate a bounded RC step response.",
            inputSchema=spec.input_schema,
            outputSchema=spec.output_schema,
            annotations=types.ToolAnnotations(readOnlyHint=True, openWorldHint=False),
        )
    ]


@server.call_tool()  # type: ignore[untyped-decorator]
async def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name != "spice_rc":
        raise ValueError("unknown simulation")
    with anyio.fail_after(3):
        return (await simulate(SpiceInput.model_validate(arguments))).model_dump(mode="json")


@server.list_resources()  # type: ignore[no-untyped-call, untyped-decorator]
async def list_resources() -> list[types.Resource]:
    return [types.Resource(uri=AnyUrl(RESOURCE), name="RC simulator", mimeType="text/plain")]


@server.read_resource()  # type: ignore[no-untyped-call, untyped-decorator]
async def read_resource(uri: AnyUrl) -> str:
    if str(uri) != RESOURCE:
        raise ValueError("resource unavailable")
    return "Constrained RC step response, simulator version 1."


@server.list_prompts()  # type: ignore[no-untyped-call, untyped-decorator]
async def list_prompts() -> list[types.Prompt]:
    return [types.Prompt(name="rc-review", description="Review an RC step-response experiment.")]


@server.get_prompt()  # type: ignore[no-untyped-call, untyped-decorator]
async def get_prompt(name: str, arguments: dict[str, str] | None) -> types.GetPromptResult:
    if name != "rc-review":
        raise ValueError("unknown prompt")
    return types.GetPromptResult(
        messages=[
            types.PromptMessage(
                role="user",
                content=types.TextContent(type="text", text="Compare the RC result with theory."),
            )
        ]
    )


def http_app(port: int = 8765) -> Starlette:
    manager = StreamableHTTPSessionManager(
        server,
        json_response=True,
        max_sessions=4,
        max_request_body_size=16 * 1024,
        session_idle_timeout=15,
        security_settings=TransportSecuritySettings(allowed_hosts=[f"127.0.0.1:{port}"]),
    )

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with manager.run():
            yield

    class RouteTarget:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            await manager.handle_request(scope, receive, send)

    return Starlette(routes=[Route("/mcp", RouteTarget())], lifespan=lifespan)


async def _stdio() -> None:
    async with stdio_server() as (read, write):
        await server.run(
            read,
            write,
            server.create_initialization_options(
                notification_options=NotificationOptions(tools_changed=True)
            ),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http-port", type=int)
    port = parser.parse_args().http_port
    if port is None:
        anyio.run(_stdio)
    else:
        import uvicorn

        uvicorn.run(http_app(port), host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    main()
