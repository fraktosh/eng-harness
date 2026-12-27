"""``eng-harness spice``, ``kicad`` and ``doctor``: the circuit command surface."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from eng_harness import analog, kicad, toolchain
from eng_harness.errors import ConfigError, HarnessError
from eng_harness.kicad.checks import Problem, Severity
from eng_harness.parts.link import Lookup

spice_app = typer.Typer(
    help="Simulate an analog circuit with ngspice and verify it.", no_args_is_help=True
)
kicad_app = typer.Typer(
    help="Check KiCad schematics and boards against real libraries.", no_args_is_help=True
)


def _json(payload: Any) -> None:
    typer.echo(json.dumps(payload, indent=2, default=str))


def _note(message: str) -> None:
    typer.echo(message, err=True)


# --------------------------------------------------------------------------- spice


@spice_app.command("families")
def spice_families(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """List the circuits that can be synthesized and verified."""
    rows = [
        {"family": family.family, "summary": family.summary, "parameters": list(family.parameters)}
        for family in analog.families()
    ]
    if as_json:
        _json(rows)
        return
    for row in rows:
        typer.echo(f"{row['family']:<20}{row['summary']}")
        typer.echo(f"{'':<20}parameters: {', '.join(row['parameters'])}")


@spice_app.command("design")
def spice_design(
    family: Annotated[str, typer.Argument(help="Family id, e.g. rc_lowpass.")],
    param: Annotated[
        list[str] | None,
        typer.Option("--param", help="Component value, repeated: --param r=1k --param c=100n."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    keep: Annotated[bool, typer.Option("--keep", help="Keep the deck, log and raw file.")] = False,
    timeout: Annotated[float, typer.Option(help="Simulator wall-clock budget in seconds.")] = 30.0,
) -> None:
    """Build a circuit, simulate it, and compare the result with the formula."""
    params: dict[str, float] = {}
    for item in param or ():
        name, _, value = item.partition("=")
        if not value:
            raise ConfigError(f"--param {item}: expected NAME=VALUE, e.g. --param r=1k")
        params[name.strip()] = analog.parse_si(value)

    design = analog.build(family, params)
    run, verification = analog.simulate(design, timeout=timeout, keep=keep)

    if as_json:
        _json(
            {
                "family": verification.family,
                "accepted": verification.accepted,
                "checks": [
                    {
                        "name": check.name,
                        "measured": check.measured,
                        "expected": check.expected,
                        "tolerance": check.tolerance,
                        "unit": check.unit,
                        "pass": check.passed,
                    }
                    for check in verification.checks
                ],
                "plot": {"name": run.plot.plotname, "points": run.plot.points},
                "netlist": run.netlist,
                "elapsed_seconds": round(run.elapsed, 3),
                "raw_sha256": hashlib.sha256(run.raw).hexdigest(),
                "directory": str(run.directory) if run.directory else None,
            }
        )
    else:
        family_info = analog.DESIGNS[verification.family]
        typer.echo(f"{verification.family}  {family_info.summary}")
        typer.echo("")
        for check in verification.checks:
            typer.echo(analog.render(check))
        typer.echo("")
        typer.echo(
            f"{run.plot.points} points, {run.elapsed:.2f} s, "
            f"raw {__import__('hashlib').sha256(run.raw).hexdigest()[:12]}"
        )
        if run.directory:
            typer.echo(f"files kept in {run.directory}")
        if not verification.accepted:
            _note("\nverification failed: the solver disagrees with the closed form")

    if not verification.accepted:
        raise typer.Exit(1)


@spice_app.command("check")
def spice_check(
    path: Annotated[str, typer.Argument(help="Netlist path, or '-' for stdin.")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Validate a netlist without running it."""
    netlist = analog.validate(_read_netlist(path))
    dangling = netlist.dangling_nodes()
    if as_json:
        _json(
            {
                "accepted": True,
                "devices": netlist.devices,
                "nodes": list(netlist.nodes),
                "analyses": list(netlist.analyses),
                "dangling_nodes": dangling,
            }
        )
        return
    typer.echo(
        f"ok: {netlist.devices} devices, {len(netlist.nodes)} nodes, "
        f"analyses: {', '.join(netlist.analyses)}"
    )
    for node in dangling:
        _note(f"warning: node '{node}' is on one pin only; SPICE may report a singular matrix")


@spice_app.command("run")
def spice_run(
    path: Annotated[str, typer.Argument(help="Netlist path, or '-' for stdin.")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
    keep: Annotated[bool, typer.Option("--keep")] = False,
    timeout: Annotated[float, typer.Option(help="Simulator wall-clock budget.")] = 30.0,
) -> None:
    """Validate a netlist, run it, and report what the plot contains."""
    netlist = analog.validate(_read_netlist(path))
    run = analog.run_netlist(netlist, timeout=timeout, keep=keep)
    if as_json:
        _json(
            {
                "plotname": run.plot.plotname,
                "variables": list(run.plot.variables),
                "points": run.plot.points,
                "complex": run.plot.complex,
                "elapsed_seconds": round(run.elapsed, 3),
                "directory": str(run.directory) if run.directory else None,
            }
        )
        return
    typer.echo(f"{run.plot.plotname}  ({run.plot.points} points)")
    for name in run.plot.variables:
        single = run.plot.single(name)
        if single is not None:
            typer.echo(f"  {name:<24}{analog.format_si(single)}")
            continue
        last = run.plot.last(name)
        if last is not None:
            typer.echo(f"  {name:<24}{analog.format_si(last.re)} (last of many)")
    typer.echo(f"{run.elapsed:.2f} s")
    if run.directory:
        typer.echo(f"files kept in {run.directory}")


def _read_netlist(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    candidate = Path(path)
    try:
        return candidate.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"{path}: no such file") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


# --------------------------------------------------------------------------- kicad


@kicad_app.command("check")
def kicad_check(
    schematic: Annotated[Path, typer.Argument(help="Schematic file (.kicad_sch).")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
    refresh: Annotated[bool, typer.Option("--refresh", help="Rebuild the library index.")] = False,
    parts: Annotated[
        bool,
        typer.Option("--parts", help="Resolve each MPN against the catalog (needs credentials)."),
    ] = False,
) -> None:
    """Resolve every symbol, footprint and part number against real sources."""
    # The project's own library tables and libs/ folder are always in scope, so an imported
    # library is visible without exporting an environment variable first.
    index = kicad.discover(refresh=refresh, project=schematic.parent)
    drawing = kicad.read(schematic)
    report = kicad.check(drawing, index)
    lookups: tuple[Lookup, ...] = ()
    problems = list(report.problems)

    if parts:
        from eng_harness.parts import backends
        from eng_harness.parts.link import check_parts

        try:
            client = backends.open_client()
        except HarnessError as exc:
            problems.append(Problem(Severity.ERROR, "parts-unavailable", str(exc)))
        else:
            lookups, extra = check_parts(drawing, client)
            problems.extend(extra)
    symbols, footprints = index.counts()
    ok = not any(problem.severity is Severity.ERROR for problem in problems)

    if as_json:
        _json(
            {
                "ok": ok,
                "file": str(schematic),
                "components": report.components,
                "libraries": {"symbols": symbols, "footprints": footprints},
                "problems": [
                    {
                        "severity": problem.severity.value,
                        "code": problem.code,
                        "reference": problem.reference,
                        "message": problem.message,
                    }
                    for problem in problems
                ],
                "parts": [
                    {
                        "reference": lookup.reference,
                        "mpn": lookup.mpn,
                        "found": lookup.found,
                        "manufacturer": lookup.part.manufacturer if lookup.part else None,
                        "stock": lookup.part.stock if lookup.part else None,
                    }
                    for lookup in lookups
                ]
                if parts
                else None,
            }
        )
    else:
        typer.echo(
            f"{schematic}: {report.components} components checked against "
            f"{symbols} symbols and {footprints} footprints"
        )
        for problem in problems:
            reference = problem.reference or "-"
            typer.echo(f"  {problem.severity.value:<8}{reference:<8}{problem.message}")
        if parts and lookups:
            typer.echo("")
            for lookup in lookups:
                part = lookup.part
                if part is None:
                    typer.echo(f"  {lookup.reference:<8}{lookup.mpn:<20}not in the catalog")
                    continue
                stock = f"{part.stock} in stock" if part.stock is not None else "stock unknown"
                typer.echo(f"  {lookup.reference:<8}{lookup.mpn:<20}{part.manufacturer:<24}{stock}")
        if ok:
            typer.echo("  ok: every part resolves to a real library entry")
        else:
            errors = sum(1 for problem in problems if problem.severity is Severity.ERROR)
            _note(f"\n{errors} error(s): something here does not exist")

    if not ok:
        raise typer.Exit(1)


def _index_or_exit(refresh: bool) -> kicad.LibraryIndex:
    return kicad.discover(refresh=refresh)


@kicad_app.command("import")
def kicad_import(
    source: Annotated[Path, typer.Argument(help="Downloaded .kicad_sym or .kicad_mod file.")],
    into: Annotated[Path, typer.Option("--into", help="Library folder to install into.")] = Path(
        "libs"
    ),
    library: Annotated[
        str | None, typer.Option("--library", help="Library nickname, e.g. SnapEDA.")
    ] = None,
) -> None:
    """Install a downloaded symbol or footprint after proving it parses."""
    imported = kicad.imports.import_file(source, into, library=library)
    typer.echo(f"imported {imported.kind.value}: {imported.library_id}")
    typer.echo(f"  {imported.path}")
    typer.echo(kicad.imports.library_hint(into))


@kicad_app.command("symbols")
def kicad_symbols(
    query: Annotated[str, typer.Argument(help="Substring to match, case-insensitive.")],
    limit: Annotated[int, typer.Option("-n", "--limit")] = 10,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Search the installed symbol libraries."""
    index = _index_or_exit(refresh=False)
    hits = index.search_symbols(query, limit)
    _print_hits(index, query, hits, "symbols", as_json)


@kicad_app.command("footprints")
def kicad_footprints(
    query: Annotated[str, typer.Argument(help="Substring to match, case-insensitive.")],
    limit: Annotated[int, typer.Option("-n", "--limit")] = 10,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Search the installed footprint libraries."""
    index = _index_or_exit(refresh=False)
    hits = index.search_footprints(query, limit)
    _print_hits(index, query, hits, "footprints", as_json)


def _print_hits(
    index: kicad.LibraryIndex, query: str, hits: list[str], kind: str, as_json: bool
) -> None:
    if as_json:
        _json({"query": query, "results": hits})
        return
    if hits:
        for hit in hits:
            typer.echo(hit)
        return
    _note(f"no {kind} match for '{query}'")
    suggestions = (
        index.suggest_symbol(query, 5) if kind == "symbols" else index.suggest_footprint(query, 5)
    )
    if suggestions:
        _note("closest installed names:")
        for suggestion in suggestions:
            _note(f"  {suggestion}")
    raise typer.Exit(1)


@kicad_app.command("erc")
def kicad_erc(
    path: Annotated[Path, typer.Argument(help="Schematic to check.")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Run ERC through kicad-cli."""
    _run_report(kicad.tools.erc(path), path, "ERC", as_json)


@kicad_app.command("drc")
def kicad_drc(
    path: Annotated[Path, typer.Argument(help="Board file (.kicad_pcb).")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Run DRC through kicad-cli."""
    _run_report(kicad.tools.drc(path), path, "DRC", as_json)


def _run_report(report: dict[str, Any], path: Path, label: str, as_json: bool) -> None:
    found = kicad.tools.violations(report)
    if as_json:
        _json(report)
    else:
        typer.echo(f"{label} on {path}: {len(found)} violation(s)")
        for violation in found[:20]:
            severity = str(violation.get("severity", "-"))
            message = str(violation.get("description") or violation.get("message") or "")
            typer.echo(f"  {severity:<10}{message}")
    if found:
        raise typer.Exit(1)


@kicad_app.command("netlist")
def kicad_netlist(
    schematic: Annotated[Path, typer.Argument(help="Schematic file.")],
    fmt: Annotated[str, typer.Option("--format", help="kicadsexpr, spice, kicadxml, …")] = "spice",
) -> None:
    """Export a netlist through kicad-cli."""
    typer.echo(kicad.tools.netlist(schematic, fmt), nl=False)


# --------------------------------------------------------------------------- doctor


def doctor(
    as_json: Annotated[bool, typer.Option("--json")] = False,
    install: Annotated[
        bool, typer.Option("--install", help="Install a missing tool with the platform manager.")
    ] = False,
) -> None:
    """Report which external tools are installed, and how to install the rest."""
    statuses = toolchain.probe_all()
    if as_json:
        _json(
            [
                {
                    "tool": status.name,
                    "purpose": status.purpose,
                    "available": status.available,
                    "path": str(status.path) if status.path else None,
                    "version": status.version,
                    "hints": list(status.hints),
                }
                for status in statuses
            ]
        )
    else:
        for status in statuses:
            if status.available:
                typer.echo(f"{status.name:<12}ok       {status.version or 'version unknown'}")
                typer.echo(f"{'':<12}         {status.path}")
                continue
            typer.echo(f"{status.name:<12}missing  {status.purpose}")
            for hint in status.hints:
                typer.echo(f"{'':<12}         {hint}")

    if install:
        for status in toolchain.missing():
            command = toolchain.run_install(status)
            _note(f"{status.name}: ran {command}")

    absent = toolchain.missing()
    if absent:
        if not as_json:
            _note(f"\nmissing: {', '.join(status.name for status in absent)}")
            _note("run `eng-harness doctor --install` to install what this platform can")
        raise typer.Exit(3)


__all__ = ["doctor", "kicad_app", "spice_app"]
