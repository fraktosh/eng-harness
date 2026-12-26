"""Opt-in catalog, execution, and evidence commands."""

from __future__ import annotations

import asyncio
import getpass
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import ValidationError

from eng_harness.catalog import load_catalog
from eng_harness.config import load_config
from eng_harness.errors import HarnessError
from eng_harness.execution.capabilities import INPUTS, capability, descriptors
from eng_harness.execution.evidence import Evidence
from eng_harness.execution.models import Denied, ExecutionError, ExecutionPlan, ToolCall
from eng_harness.execution.supervisor import Supervisor
from eng_harness.registry import Registry

catalog = typer.Typer(help="Inspect EECS capability and source coverage.")
evidence = typer.Typer(help="Read and verify execution evidence bundles.")
ConfigOption = Annotated[Path | None, typer.Option("--config", help="Path to config.yaml.")]


def _json(output: Any) -> None:
    typer.echo(json.dumps(output, ensure_ascii=False, indent=2))


@catalog.command("list")
def catalog_list() -> None:
    """List all catalog records as JSON."""
    data = load_catalog()
    _json([entry.model_dump(mode="json") for entry in data.records.values()])


@catalog.command("show")
def catalog_show(identifier: int) -> None:
    """Show one catalog record with source details."""
    data = load_catalog()
    record = data.records.get(str(identifier))
    if record is None:
        raise HarnessError("unknown catalog ID")
    _json(
        record.model_dump(mode="json")
        | {
            "source_details": {
                key: data.sources[key].model_dump(mode="json") for key in record.sources
            }
        }
    )


@catalog.command("validate")
def catalog_validate(
    previous: Annotated[
        Path | None, typer.Option(help="Previous catalog for transition checks.")
    ] = None,
    config_path: ConfigOption = None,
) -> None:
    """Validate all 100 records, skill references and status evidence."""
    data = load_catalog()
    data.validate_records(
        Registry.discover(load_config(config_path).domain_dirs),
        load_catalog(previous) if previous is not None else None,
    )
    _json(
        {
            "records": len(data.records),
            "catalog_version": data.catalog_version,
            "mcp": data.mcp_version,
        }
    )


@catalog.command("report")
def catalog_report() -> None:
    """Render the current coverage report as Markdown."""
    typer.echo(load_catalog().report(), nl=False)


@evidence.command("show")
def evidence_show(run_id: str, config_path: ConfigOption = None) -> None:
    """Show a verified run's seal and records as JSON."""
    store = Evidence(load_config(config_path).execution.evidence_dir, run_id)
    _json(store.verify())


@evidence.command("verify")
def evidence_verify(
    run_id: str,
    expected_head: Annotated[str | None, typer.Option(help="Previously trusted head.")] = None,
    config_path: ConfigOption = None,
) -> None:
    """Check record order, the run seal and every referenced artifact."""
    store = Evidence(load_config(config_path).execution.evidence_dir, run_id)
    _json(store.verify(expected_head)["seal"])


def discover() -> None:
    """List built-in executable capability schemas as JSON."""
    _json([item.model_dump(mode="json") for item in descriptors()])


async def _confirm(call: ToolCall, arguments: dict[str, Any]) -> bool:
    if not sys.stdin.isatty():
        return False
    typer.echo(
        json.dumps(
            {
                "run": call.run_id,
                "device": call.device,
                "tool": call.tool,
                "arguments": arguments,
                "argument_hash": call.arguments_hash,
                "artifacts": call.artifact_hashes,
            }
        ),
        err=True,
    )
    return await asyncio.to_thread(typer.confirm, "Approve this exact simulated call?", err=True)


def execute(
    plan_file: Annotated[Path, typer.Argument(help="Path to a bounded JSON plan.")],
    run: Annotated[
        bool, typer.Option("--execute", help="Dispatch a validated simulation plan.")
    ] = False,
    prompt: Annotated[
        str, typer.Option(help="Optional request text, recorded only as a tainted hash.")
    ] = "",
    config_path: ConfigOption = None,
) -> None:
    """Validate a plan or explicitly run it under the configured policy."""
    try:
        with plan_file.open("rb") as handle:
            content = handle.read(16385)
        if len(content) > 16384:
            raise ExecutionError("plan file exceeds 16 KiB")
        plan = ExecutionPlan.model_validate_json(content)
    except (OSError, ValidationError) as exc:
        raise ExecutionError("cannot read or validate the execution plan") from exc
    config = load_config(config_path)
    if not run:
        descriptor = capability(plan.capability)
        try:
            INPUTS[plan.capability].model_validate(plan.arguments)
        except ValidationError as exc:
            raise Denied("input schema validation failed") from exc
        _json(
            {"plan": plan.model_dump(mode="json"), "capability": descriptor.model_dump(mode="json")}
        )
        return
    supervisor = Supervisor(config.execution, Registry.discover(config.domain_dirs))
    result = asyncio.run(
        supervisor.run(plan, user=getpass.getuser(), confirm=_confirm, prompt=prompt)
    )
    _json(result.model_dump(mode="json"))
    if result.status != "passed":
        raise ExecutionError(f"execution {result.status}; inspect evidence for run {result.run_id}")
