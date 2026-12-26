"""MCP 2025-11-25 client for the bounded, allowlisted Phase 1 simulator."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any

import anyio
import httpx
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.context import RequestContext
from mcp.shared.exceptions import McpError
from mcp.shared.session import RequestResponder
from pydantic import AnyUrl

from eng_harness import __version__
from eng_harness.execution.capabilities import capability
from eng_harness.execution.hooks import Hooks
from eng_harness.execution.models import Denied, ExecutionError, fingerprint
from eng_harness.execution.spice import SIMULATOR, SpiceInput, SpiceWireResult

SPEC = "2025-11-25"
RESOURCE = "harness://phase1/rc"
MAX_PAGES = 8
MAX_HTTP_BODY = 256 * 1024


class _BoundedStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream) -> None:
        self.stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > MAX_HTTP_BODY:
                raise ExecutionError("MCP HTTP response exceeded size limit")
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


class _PinnedTransport(httpx.AsyncBaseTransport):
    def __init__(self, url: httpx.URL, transport: httpx.AsyncBaseTransport | None) -> None:
        self.url = url
        self.transport = transport or httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url != self.url:
            raise Denied("MCP HTTP redirect or destination change blocked")
        request.headers["Accept-Encoding"] = "identity"
        response = await self.transport.handle_async_request(request)
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            await response.aclose()
            raise Denied("compressed MCP HTTP responses are disabled")
        if response.is_stream_consumed:
            if len(response.content) > MAX_HTTP_BODY:
                raise Denied("MCP HTTP response exceeded size limit")
        elif isinstance(response.stream, httpx.AsyncByteStream):
            response.stream = _BoundedStream(response.stream)
        else:
            raise Denied("unexpected MCP HTTP response stream")
        return response

    async def aclose(self) -> None:
        await self.transport.aclose()


class MCPClient:
    def __init__(
        self,
        hooks: Hooks,
        timeout: float,
        endpoint: str | None = None,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.hooks = hooks
        self.timeout = timeout
        self.endpoint = endpoint
        self._http_transport = http_transport
        self._changes = 0
        self._broken = False

    async def _message(
        self,
        message: RequestResponder[types.ServerRequest, types.ClientResult]
        | types.ServerNotification
        | Exception,
    ) -> None:
        if isinstance(message, Exception):
            self._broken = True
            self.hooks.evidence.record("mcp_transport_error", type=type(message).__name__)
        elif isinstance(message, types.ServerNotification) and isinstance(
            message.root, types.ToolListChangedNotification
        ):
            self._changes += 1
            try:
                await self.hooks.emit("tool_list_changed", generation=self._changes)
            except ExecutionError:
                self._broken = True

    async def _elicitation(
        self, context: RequestContext[ClientSession, Any, Any], params: types.ElicitRequestParams
    ) -> types.ElicitResult:
        try:
            await self.hooks.emit("elicitation_request", mode=params.mode or "form", taint="mcp")
            await self.hooks.emit("elicitation_response", action="decline")
        except ExecutionError:
            self._broken = True
        return types.ElicitResult(action="decline")

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[ClientSession]:
        def session(read: Any, write: Any) -> ClientSession:
            return ClientSession(
                read,
                write,
                read_timeout_seconds=timedelta(seconds=self.timeout),
                client_info=types.Implementation(name="eng-harness", version=__version__),
                message_handler=self._message,
                elicitation_callback=self._elicitation,
            )

        if self.endpoint is not None:
            url = httpx.URL(self.endpoint)
            if (
                url.scheme != "http"
                or url.host not in {"127.0.0.1", "::1"}
                or url.userinfo
                or url.query
                or url.fragment
                or url.path != "/mcp"
            ):
                raise Denied("MCP HTTP is restricted to the configured loopback /mcp endpoint")
            async with (
                httpx.AsyncClient(
                    timeout=httpx.Timeout(self.timeout),
                    trust_env=False,
                    transport=_PinnedTransport(url, self._http_transport),
                ) as http,
                streamable_http_client(str(url), http_client=http) as (read, write, _),
                session(read, write) as client,
            ):
                yield client
        else:
            # SDK copies a small platform baseline. Only host import paths are added.
            paths = [entry for entry in sys.path if Path(entry).is_absolute()]
            server = StdioServerParameters(
                command=sys.executable,
                args=["-m", "eng_harness.execution.mcp_server"],
                env={"PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1"},
            )
            with open(os.devnull, "w", encoding="utf-8") as server_log:
                async with (
                    stdio_client(server, errlog=server_log) as (read, write),
                    session(read, write) as client,
                ):
                    yield client

    async def _discover(self, client: ClientSession) -> str:
        expected = capability("spice_rc")
        advertised: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            page = await client.list_tools(
                params=types.PaginatedRequestParams(cursor=cursor) if cursor else None
            )
            for tool in page.tools:
                if tool.name in advertised or len(advertised) >= 32:
                    raise Denied("duplicate or excessive MCP tool descriptors")
                advertised[tool.name] = tool.model_dump(mode="json", exclude_none=True)
                if tool.name == expected.name and (
                    tool.inputSchema != expected.input_schema
                    or tool.outputSchema != expected.output_schema
                ):
                    raise Denied("MCP tool schema differs from the trusted schema")
            cursor = page.nextCursor
            if not cursor:
                break
        else:
            raise Denied("MCP tool discovery exceeded page limit")
        if expected.name not in advertised:
            raise Denied("required MCP tool missing")
        digest = fingerprint(advertised)
        await self.hooks.emit(
            "capability_discovery", tool_count=len(advertised), digest=digest, taint="mcp"
        )
        return digest

    async def _call(self, client: ClientSession, spec: SpiceInput) -> SpiceWireResult:
        # SDK v1.30.0 assigns IDs synchronously and does not send cancellation itself.
        # This wrapper owns the session and issues only one request at a time.
        request_id = client._request_id
        try:
            result = await client.call_tool("spice_rc", spec.model_dump(mode="json"))
        except (asyncio.CancelledError, McpError) as exc:
            if isinstance(exc, McpError) and exc.error.code != 408:
                raise
            with anyio.move_on_after(0.2, shield=True):
                await client.send_notification(
                    types.ClientNotification(
                        types.CancelledNotification(
                            params=types.CancelledNotificationParams(requestId=request_id)
                        )
                    )
                )
            if isinstance(exc, McpError):
                raise asyncio.TimeoutError from exc
            raise
        if result.isError or result.structuredContent is None:
            raise ExecutionError("MCP tool reported failure or returned unstructured output")
        if self._broken or self._changes:
            raise Denied("MCP capability or connection changed during invocation")
        return SpiceWireResult.model_validate(result.structuredContent)

    async def run(
        self, spec: SpiceInput, authorize: Callable[[], None] | None = None
    ) -> SpiceWireResult:
        failure: Exception | None = None
        reply: SpiceWireResult | None = None
        try:
            async with self._session() as client:
                try:
                    initialized = await client.initialize()
                    if (
                        initialized.protocolVersion != SPEC
                        or initialized.capabilities.tools is None
                    ):
                        raise Denied("required MCP protocol or capability not negotiated")
                    if (
                        initialized.serverInfo.name != "eng-harness-rc"
                        or initialized.serverInfo.version != SIMULATOR
                    ):
                        raise Denied(
                            "MCP server identity or simulator version differs from the pin"
                        )
                    await self.hooks.emit(
                        "server_initialized",
                        protocol=SPEC,
                        sdk=version("mcp"),
                        server="eng-harness-rc",
                        server_version=SIMULATOR,
                        adapter="phase1-mcp/1",
                        transport="http" if self.endpoint else "stdio",
                    )
                    first = await self._discover(client)
                    if initialized.capabilities.resources is not None:
                        resources = await client.list_resources(params=None)
                        await self.hooks.emit(
                            "capability_discovery", resources=len(resources.resources)
                        )
                        if any(str(resource.uri) == RESOURCE for resource in resources.resources):
                            resource_result = await client.read_resource(AnyUrl(RESOURCE))
                            await self.hooks.emit(
                                "resource_access",
                                uri=RESOURCE,
                                taint="mcp",
                                digest=fingerprint(resource_result.model_dump(mode="json")),
                            )
                    if initialized.capabilities.prompts is not None:
                        prompts = await client.list_prompts(params=None)
                        await self.hooks.emit("capability_discovery", prompts=len(prompts.prompts))
                    if first != await self._discover(client) or self._changes or self._broken:
                        raise Denied("MCP capabilities changed after discovery")
                    if authorize is not None:
                        authorize()
                    reply = await self._call(client, spec)
                except McpError as exc:
                    failure = (
                        asyncio.TimeoutError()
                        if exc.error.code == 408
                        else ExecutionError("MCP request failed")
                    )
                except (ExecutionError, asyncio.TimeoutError) as exc:
                    failure = exc
                except Exception:
                    failure = ExecutionError("MCP protocol or structured output rejected")
        except asyncio.CancelledError:
            raise
        except Exception:
            if failure is None:
                failure = ExecutionError("MCP transport disconnected or failed")
        finally:
            self.hooks.evidence.record("mcp_shutdown")
        if failure is not None:
            raise failure
        if reply is None:
            raise ExecutionError("MCP session produced no result")
        return reply
