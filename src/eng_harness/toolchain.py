"""External tools the harness drives, and how to get them.

``eng-harness doctor`` prints this. The rule: never report a missing tool without the command
that installs it for the platform the user is on.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from eng_harness import analog
from eng_harness.errors import HarnessError
from eng_harness.kicad import tools as kicad_tools

#: Seconds allowed for an unattended install.
INSTALL_TIMEOUT = 900.0
#: Prefixes safe to run without a password prompt.
UNATTENDED = ("brew install", "apt-get install", "dnf install", "pacman -S ")


@dataclass(frozen=True)
class ToolStatus:
    """What the doctor found for one tool."""

    name: str
    purpose: str
    path: Path | None = None
    version: str | None = None
    hints: tuple[str, ...] = field(default_factory=tuple)

    @property
    def available(self) -> bool:
        return self.path is not None


def probe_all() -> tuple[ToolStatus, ...]:
    """Probe every external tool the circuit paths use."""
    return (probe_ngspice(), probe_kicad_cli())


def probe_ngspice() -> ToolStatus:
    path = analog.locate()
    return ToolStatus(
        name="ngspice",
        purpose="run analog decks and read back operating points, AC and transient data",
        path=path,
        version=analog.version() if path else None,
        hints=analog.install_hints(),
    )


def probe_kicad_cli() -> ToolStatus:
    path = kicad_tools.locate()
    return ToolStatus(
        name="kicad-cli",
        purpose="ERC, DRC, netlist and SPICE export for KiCad projects",
        path=path,
        version=kicad_tools.version() if path else None,
        hints=kicad_tools.install_hints(),
    )


def missing() -> tuple[ToolStatus, ...]:
    """The tools that are not installed."""
    return tuple(status for status in probe_all() if not status.available)


def is_unattended(hint: str) -> bool:
    """True when a hint can run without a password prompt or a question."""
    lower = hint.strip().lower()
    if lower.startswith("sudo ") or "winget" in lower or "http" in lower:
        return False
    return any(lower.startswith(prefix) or f" {prefix}" in lower for prefix in UNATTENDED)


def install_plan(status: ToolStatus) -> Sequence[str]:
    """The hints that can be run unattended, in order."""
    return tuple(hint for hint in status.hints if is_unattended(hint))


def run_install(status: ToolStatus) -> str:
    """Run the first unattended install command for a missing tool.

    Returns what was run. Anything needing `sudo` is refused rather than run blind: a tool
    cannot answer a password prompt on the user's behalf.
    """
    plan = install_plan(status)
    if not plan:
        raise HarnessError(
            f"{status.name}: no unattended install command for this platform; run one of:\n"
            + "\n".join(f"  {hint}" for hint in status.hints)
        )
    command = plan[0]
    words = command.split()
    program = words[0]
    binary = shutil.which(program)
    if binary is None:
        raise HarnessError(f"{status.name}: {program} is not installed here either")
    completed = subprocess.run(
        [binary, *words[1:]],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=INSTALL_TIMEOUT,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(Path.home()),
            "TMPDIR": tempfile.gettempdir(),
        },
        check=False,
    )
    if completed.returncode != 0:
        tail = completed.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = " | ".join(tail[-3:]) if tail else "no output"
        raise HarnessError(f"{status.name}: '{command}' exited {completed.returncode}: {detail}")
    return command
