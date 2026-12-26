"""Drive ``kicad-cli``: ERC, DRC and netlist export.

KiCad's own checks stay authoritative; this module only runs them and reads the JSON they
produce, so the harness never reimplements a rule KiCad already enforces.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from eng_harness.errors import KicadError, ToolMissingError

#: Environment override for the binary.
ENV_OVERRIDE = "ENG_HARNESS_KICAD_CLI"
#: ERC/DRC on a large board can take a while.
DEFAULT_TIMEOUT = 300.0
#: Netlist formats kicad-cli accepts.
NETLIST_FORMATS = frozenset(
    {"kicadsexpr", "kicadxml", "cadstar", "orcadpcb2", "spice", "spicemodel", "pads", "allegro"}
)


def install_hints() -> tuple[str, ...]:
    """Commands or packages that install kicad-cli on this platform."""
    import sys

    if sys.platform == "darwin":
        return ("brew install --cask kicad", "kicad-cli ships inside the KiCad application bundle")
    if sys.platform.startswith("win"):
        return ("winget install --id KiCad.KiCad", "kicad-cli ships inside the KiCad installation")
    return ("sudo apt-get install -y kicad", "kicad-cli ships in the kicad package")


def _bundle_paths() -> list[Path]:
    import sys

    if sys.platform == "darwin":
        return [Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")]
    if sys.platform.startswith("win"):
        return [
            Path(r"C:\Program Files\KiCad\bin\kicad-cli.exe"),
            Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"),
        ]
    return []


def locate() -> Path | None:
    """Find kicad-cli: environment override, then ``PATH``, then the usual install location."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return candidate
    found = shutil.which("kicad-cli")
    if found:
        return Path(found)
    return next((path for path in _bundle_paths() if path.is_file()), None)


def version() -> str | None:
    """First line of kicad-cli's version output."""
    binary = locate()
    if binary is None:
        return None
    try:
        completed = subprocess.run(
            [str(binary), "version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = completed.stdout.decode("utf-8", "replace") or completed.stderr.decode(
        "utf-8", "replace"
    )
    return next((line.strip() for line in text.splitlines() if line.strip()), None)


def _run(args: list[str], *, timeout: float = DEFAULT_TIMEOUT) -> str:
    binary = locate()
    if binary is None:
        raise ToolMissingError("kicad-cli", install_hints())
    try:
        completed = subprocess.run(
            [str(binary), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env={"TMPDIR": tempfile.gettempdir(), "HOME": os.path.expanduser("~")},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise KicadError(f"kicad-cli did not finish within {timeout:.0f} s") from exc
    except OSError as exc:
        raise ToolMissingError("kicad-cli", install_hints()) from exc
    stdout = completed.stdout.decode("utf-8", "replace")
    stderr = completed.stderr.decode("utf-8", "replace")
    if completed.returncode != 0:
        detail = (stderr or stdout).strip().splitlines()
        tail = " | ".join(detail[-3:]) if detail else "no output"
        raise KicadError(f"kicad-cli exited {completed.returncode}: {tail}")
    return stdout


def _report(args: list[str], path: Path, label: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="eng-harness-kicad-") as directory:
        output = Path(directory) / f"{label}.json"
        _run([*args, "--format", "json", "-o", str(output), str(path)])
        try:
            payload = json.loads(output.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KicadError(f"{label}: kicad-cli wrote no readable JSON report") from exc
    if not isinstance(payload, dict):
        raise KicadError(f"{label}: unexpected report shape from kicad-cli")
    return payload


def erc(schematic: Path) -> dict[str, Any]:
    """Run ERC and return kicad-cli's JSON report."""
    return _report(["sch", "erc"], schematic, "erc")


def drc(board: Path) -> dict[str, Any]:
    """Run DRC and return kicad-cli's JSON report."""
    return _report(["pcb", "drc"], board, "drc")


def netlist(schematic: Path, fmt: str = "spice") -> str:
    """Export a netlist in ``fmt`` and return its text."""
    if fmt not in NETLIST_FORMATS:
        allowed = ", ".join(sorted(NETLIST_FORMATS))
        raise KicadError(f"unknown netlist format '{fmt}' (choose one of: {allowed})")
    with tempfile.TemporaryDirectory(prefix="eng-harness-kicad-") as directory:
        output = Path(directory) / f"netlist.{fmt}"
        _run(["sch", "export", "netlist", "--format", fmt, "-o", str(output), str(schematic)])
        try:
            return output.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise KicadError(f"kicad-cli wrote no {fmt} netlist") from exc


def export_spice(schematic: Path) -> str:
    """Export a SPICE netlist, the step before :mod:`eng_harness.analog` runs it."""
    return netlist(schematic, "spice")


def violations(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The violation list from an ERC or DRC report, whatever the key is called."""
    for key in ("violations", "items", "errors"):
        found = report.get(key)
        if isinstance(found, list):
            return [item for item in found if isinstance(item, dict)]
    for sheet in report.get("sheets", []) or []:
        if isinstance(sheet, dict):
            found = sheet.get("violations")
            if isinstance(found, list):
                return [item for item in found if isinstance(item, dict)]
    return []
