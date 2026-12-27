"""A DigiKey MCP server, so an agent can check a part instead of remembering one.

There is no official DigiKey MCP server; this one wraps the vendor's own Product Search API v4,
which is the reliable source. Credentials arrive from the environment of whatever launches the
server, so the MCP client never receives a secret.

Run it with ``eng-harness parts-mcp`` and register that command as a stdio server.
"""

from __future__ import annotations

import json
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server

from eng_harness.parts.digikey import DigiKeyClient, PartsError
from eng_harness.parts.sources import SOURCES

SERVER_NAME = "eng-harness-parts"
SERVER_VERSION = "1.0.0"

server = Server(SERVER_NAME, version=SERVER_VERSION)


def _text(value: Any) -> str:
    return json.dumps(value, indent=2, default=str)


@server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="search_parts",
            description="Search the DigiKey catalog for orderable parts.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords, e.g. 'LM358 SOIC'"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                },
                "required": ["query"],
            },
        ),
        types.Tool(
            name="get_part",
            description="Fetch one part number with pricing, stock and datasheet link.",
            inputSchema={
                "type": "object",
                "properties": {
                    "number": {
                        "type": "string",
                        "description": "Orderable part number, e.g. LM358DR",
                    }
                },
                "required": ["number"],
            },
        ),
        types.Tool(
            name="library_sources",
            description=(
                "Where valid KiCad symbol and footprint files can come from, and which of those "
                "a tool may fetch itself."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()  # type: ignore[untyped-decorator]
async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
    arguments = arguments or {}
    try:
        if name == "search_parts":
            client = DigiKeyClient.from_env()
            parts = client.search(str(arguments.get("query", "")), int(arguments.get("limit", 10)))
            return [_result({"parts": [_as_dict(part) for part in parts]})]
        if name == "get_part":
            client = DigiKeyClient.from_env()
            return [_result(_as_dict(client.product(str(arguments.get("number", "")))))]
        if name == "library_sources":
            return [
                _result(
                    [
                        {
                            "key": source.key,
                            "name": source.name,
                            "access": source.access.value,
                            "supplies": source.supplies,
                            "how": source.how,
                            "tool_can_fetch": source.usable_by_a_tool,
                        }
                        for source in SOURCES
                    ]
                )
            ]
    except PartsError as exc:
        return [types.TextContent(type="text", text=f"error: {exc}")]
    return [types.TextContent(type="text", text=f"error: unknown tool '{name}'")]


def _result(payload: Any) -> types.TextContent:
    return types.TextContent(type="text", text=_text(payload))


def _as_dict(part: Any) -> dict[str, Any]:
    return {
        "number": part.number,
        "manufacturer": part.manufacturer,
        "description": part.description,
        "status": part.status,
        "datasheet": part.datasheet,
        "stock": part.stock,
        "prices": [
            {"quantity": break_.quantity, "unit_price": break_.unit_price} for break_ in part.prices
        ],
        "source": part.source,
    }


async def _serve() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options(NotificationOptions()))


def main() -> None:
    """Entry point used by ``eng-harness parts-mcp``."""
    anyio.run(_serve)


if __name__ == "__main__":  # pragma: no cover
    main()
