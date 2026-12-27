"""Commands for compact terminal output and MCP relay sessions."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path
from typing import Annotated

import typer

from eng_harness.compaction.claude import LOG_PROGRAMS, hook_output
from eng_harness.compaction.relay import relay
from eng_harness.compaction.terminal import compact_command
from eng_harness.compaction.text import MAX_BYTES, parse_json
from eng_harness.errors import ConfigError


def terminal(
    command: Annotated[list[str], typer.Argument(help="Command and arguments, following --.")],
    raw: Annotated[bool, typer.Option(help="Forward the command's output unchanged.")] = False,
) -> None:
    """Run a local command and condense successful machine-readable output and logs."""
    code = compact_command(command, raw=raw)
    if code:
        raise typer.Exit(code)


def proxy(
    command: Annotated[list[str], typer.Argument(help="MCP server command, following --.")],
    log_tool: Annotated[
        list[str] | None, typer.Option("--log-tool", help="Exact tool name with display-only logs.")
    ] = None,
) -> None:
    """Relay a stdio MCP server and compact eligible text in successful tool results."""
    code = relay(command, log_tools=frozenset(log_tool or ()))
    if code:
        raise typer.Exit(code)


def claude_hook(
    log_tool: Annotated[
        list[str] | None,
        typer.Option("--log-tool", help="Exact MCP hook tool name (mcp__server__tool)."),
    ] = None,
) -> None:
    """Filter model-facing Claude Code tool output using its PostToolUse contract."""
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return
    try:
        replacement = hook_output(parse_json(data), log_tools=frozenset(log_tool or ()))
    except (ValueError, RecursionError):
        return
    if replacement is not None:
        typer.echo(json.dumps(replacement))


def shims(
    directory: Annotated[Path, typer.Argument(help="Directory for opt-in POSIX executable shims.")],
    program: Annotated[
        list[str] | None,
        typer.Option("--program", help="Choose from supported log-producing programs."),
    ] = None,
) -> None:
    """Generate local terminal wrappers for use through PATH."""
    if os.name != "posix":
        raise ConfigError("terminal shims require a POSIX shell")
    selected = program or list(LOG_PROGRAMS)
    if set(selected) - set(LOG_PROGRAMS):
        raise ConfigError("unsupported terminal shim program")
    directory = directory.resolve()
    path = os.pathsep.join(
        entry for entry in os.get_exec_path() if Path(entry).resolve() != directory
    )
    scripts: dict[Path, str] = {}
    for name in dict.fromkeys(selected):
        executable = shutil.which(name, path=path)
        if executable is None:
            continue
        launcher = shlex.join(
            [sys.executable, "-m", "eng_harness.cli.main", "compact", "--", executable]
        )
        scripts[directory / name] = f'#!/bin/sh\nexec {launcher} "$@"\n'
    if not scripts:
        raise ConfigError("no requested programs found on PATH")
    for target, content in scripts.items():
        if target.is_symlink() or (
            target.exists() and (not target.is_file() or target.read_text() != content)
        ):
            raise ConfigError(f"existing file in shim directory: {target}")
    directory.mkdir(parents=True, exist_ok=True)
    for target, content in scripts.items():
        if not target.exists():
            with target.open("x", encoding="utf-8") as handle:
                handle.write(content)
        target.chmod(0o755)
    typer.echo(f'export PATH={shlex.quote(str(directory))}:"$PATH"')
