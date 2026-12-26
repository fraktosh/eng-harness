"""Run a validated deck with the real ngspice binary and read back its plot.

Nothing here trusts the deck: it arrives already validated by
:func:`eng_harness.analog.netlist.validate`. ngspice runs without a shell, with a cleared
environment, a wall-clock deadline and a temporary working directory that is removed afterwards.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from eng_harness.analog.netlist import Netlist
from eng_harness.analog.rawfile import Plot, parse
from eng_harness.errors import SimulationError, SpiceOutputError, ToolMissingError

#: Environment variable that points at a specific ngspice build.
ENV_OVERRIDE = "ENG_HARNESS_NGSPICE"
#: Largest log kept from the simulator.
MAX_LOG_BYTES = 1024 * 1024
#: Default wall-clock budget.
DEFAULT_TIMEOUT = 30.0


def install_hints() -> tuple[str, ...]:
    """Commands that install ngspice on this platform, most likely first."""
    import sys

    if sys.platform == "darwin":
        return ("brew install ngspice", "or build from source: https://ngspice.sourceforge.io")
    if sys.platform.startswith("win"):
        return (
            "winget install --id KiCad.KiCad   (KiCad ships ngspice)",
            "or use a build from https://ngspice.sourceforge.io/download.html",
        )
    return (
        "sudo apt-get install -y ngspice",
        "sudo dnf install -y ngspice",
    )


def locate() -> Path | None:
    """Find ngspice: the environment override first, then ``PATH``."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return candidate
    found = shutil.which("ngspice")
    return Path(found) if found else None


def version() -> str | None:
    """First line of the simulator's version banner, if it runs."""
    binary = locate()
    if binary is None:
        return None
    try:
        completed = subprocess.run(
            [str(binary), "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            env={"TMPDIR": tempfile.gettempdir()},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = completed.stdout.decode("utf-8", "replace") or completed.stderr.decode(
        "utf-8", "replace"
    )
    lines = [line.strip(" *") for line in text.splitlines() if line.strip(" *")]
    # The banner opens with a row of asterisks; the useful token is "ngspice-47".
    for line in lines:
        if match := re.search(r"ngspice[- ]?[\w.]+", line, re.IGNORECASE):
            return match.group(0)
    return lines[0] if lines else None


@dataclass(frozen=True)
class Run:
    """Everything one simulation produced."""

    netlist: str
    log: str
    raw: bytes
    plot: Plot
    elapsed: float
    #: Where the files went, when the caller asked to keep them.
    directory: Path | None = None


def run_netlist(netlist: Netlist, *, timeout: float = DEFAULT_TIMEOUT, keep: bool = False) -> Run:
    """Run ``netlist`` and parse the resulting plot."""
    binary = locate()
    if binary is None:
        raise ToolMissingError("ngspice", install_hints())

    workdir = Path(tempfile.mkdtemp(prefix="eng-harness-spice-"))
    deck = workdir / "deck.cir"
    raw_path = workdir / "out.raw"
    log_path = workdir / "ngspice.log"
    deck.write_text(netlist.text, encoding="ascii")
    env = {"TMPDIR": tempfile.gettempdir()}
    started = time.monotonic()
    try:
        completed = subprocess.run(
            [
                str(binary),
                "-b",
                "-o",
                str(log_path),
                "-r",
                str(raw_path),
                str(deck),
            ],
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        _cleanup(workdir, keep)
        raise SimulationError(f"ngspice did not finish within {timeout:.0f} s") from exc
    except OSError as exc:
        _cleanup(workdir, keep)
        raise ToolMissingError("ngspice", install_hints()) from exc
    elapsed = time.monotonic() - started

    log = _read_log(log_path, completed.stdout)
    try:
        raw = raw_path.read_bytes()
    except OSError as exc:
        tail = _tail(log)
        _cleanup(workdir, keep)
        raise SimulationError(
            f"ngspice wrote no plot; log says: {tail}"
            if completed.returncode == 0
            else f"exit {completed.returncode}: {tail}"
        ) from exc
    if completed.returncode != 0:
        tail = _tail(log)
        _cleanup(workdir, keep)
        raise SimulationError(f"ngspice exited {completed.returncode}: {tail}")
    if error := _first_error(log):
        _cleanup(workdir, keep)
        raise SimulationError(error)

    try:
        plot = parse(raw)
    except SpiceOutputError:
        _cleanup(workdir, keep)
        raise
    kept = workdir if keep else None
    if not keep:
        _cleanup(workdir, keep)
    return Run(netlist.text, log, raw, plot, elapsed, kept)


def _cleanup(workdir: Path, keep: bool) -> None:
    if not keep:
        shutil.rmtree(workdir, ignore_errors=True)


def _read_log(path: Path, stdout: bytes) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        data = stdout
    return data[:MAX_LOG_BYTES].decode("utf-8", "replace")


def _tail(log: str) -> str:
    """The last few useful log lines, for an error that fits on a terminal."""
    lines = [line.strip() for line in log.splitlines() if line.strip()]
    return " | ".join(lines[-4:])


#: Log lines that mean the numbers in the plot are not a solution.
_FATAL_MARKERS = ("singular matrix", "no convergence", "fatal error")


def _first_error(log: str) -> str | None:
    """ngspice exits 0 for some fatal decks and only says so in the log.

    A singular matrix is the important case: ngspice prints a warning, writes a plot full of
    whatever the solver had, and returns success. Reporting those numbers as a result would be
    worse than failing, so any fatal marker becomes a :class:`SimulationError`.
    """
    for line in log.splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("error") or " error:" in lower or lower.startswith("fatal"):
            return stripped
        if any(marker in lower for marker in _FATAL_MARKERS):
            return f"{stripped} (the circuit has no solution; check for a node with no DC path)"
    return None
