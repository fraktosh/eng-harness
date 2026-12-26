"""``eng-harness parts``: check a part against the catalog instead of remembering one."""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer

from eng_harness.parts import SOURCES, backends
from eng_harness.parts.digikey import Part

parts_app = typer.Typer(help="Look up real parts in the DigiKey catalog.", no_args_is_help=True)


def _json(payload: Any) -> None:
    typer.echo(json.dumps(payload, indent=2, default=str))


def _as_dict(part: Part) -> dict[str, Any]:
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


def _print_part(part: Part) -> None:
    typer.echo(f"{part.number}  {part.manufacturer}")
    if part.description:
        typer.echo(f"  {part.description}")
    details = []
    if part.status:
        details.append(part.status)
    if part.stock is not None:
        details.append(f"{part.stock} in stock")
    if details:
        typer.echo(f"  {' | '.join(details)}")
    for price in part.prices[:4]:
        typer.echo(f"  {price.quantity:>6}  {price.unit_price:>10.4f} {price.currency}")
    if part.datasheet:
        typer.echo(f"  {part.datasheet}")


@parts_app.command("search")
def parts_search(
    query: Annotated[str, typer.Argument(help="Keywords, e.g. 'LM358 SOIC'.")],
    limit: Annotated[int, typer.Option("-n", "--limit", min=1, max=50)] = 10,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Search the catalog for orderable parts."""
    parts = backends.open_client().search(query, limit)
    if as_json:
        _json([_as_dict(part) for part in parts])
        return
    if not parts:
        typer.echo("no parts matched")
        raise typer.Exit(1)
    for index, part in enumerate(parts):
        if index:
            typer.echo("")
        _print_part(part)


@parts_app.command("show")
def parts_show(
    number: Annotated[str, typer.Argument(help="Orderable part number, e.g. LM358DR.")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Show one part with pricing, stock and datasheet link."""
    part = backends.open_client().product(number)
    if as_json:
        _json(_as_dict(part))
        return
    _print_part(part)


@parts_app.command("sources")
def parts_sources(
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Where valid KiCad library files come from, and what a tool may fetch itself."""
    rows = [
        {
            "key": source.key,
            "name": source.name,
            "access": source.access.value,
            "supplies": list(source.supplies),
            "how": source.how,
            "tool_can_fetch": source.usable_by_a_tool,
            "note": source.note,
        }
        for source in SOURCES
    ]
    if as_json:
        _json(rows)
        return
    state = backends.describe()
    typer.echo(
        f"backend: {state['preferred']}"
        + (
            f" (digikey-api {state['library_version']})"
            if state["preferred"] == "library" and state["library_version"]
            else ""
        )
    )
    typer.echo("")
    for row in rows:
        fetchable = "tool can fetch" if row["tool_can_fetch"] else "needs a human or a contract"
        typer.echo(f"{row['key']:<16}{row['access']:<9}{fetchable}")
        typer.echo(f"{'':<16}{row['how']}")
        if row["note"]:
            typer.echo(f"{'':<16}{row['note']}")


@parts_app.command("mcp")
def parts_mcp() -> None:
    """Serve the parts catalog over MCP on stdio."""
    from eng_harness.parts.mcp_server import main as serve

    serve()


__all__ = ["parts_app"]
