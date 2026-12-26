"""Generate, run, and independently verify the Phase 1 RC simulation."""

from __future__ import annotations

import asyncio
import math
import os
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field, ValidationError

from eng_harness.execution.models import Contract, ExecutionError

SIMULATOR = "bounded-rc-euler/1"


class SpiceInput(Contract):
    voltage_v: float = Field(gt=0, le=50)
    resistance_ohm: float = Field(ge=1, le=1e7)
    capacitance_f: float = Field(ge=1e-12, le=1)
    time_constants: float = Field(default=1.0, ge=0.05, le=10)
    steps: int = Field(default=1000, ge=200, le=5000)

    @property
    def stop(self) -> float:
        return self.resistance_ohm * self.capacitance_f * self.time_constants

    def netlist(self) -> bytes:
        return (
            "* eng-harness RC transient format=1\n"
            f"V1 in 0 DC {self.voltage_v:.17g}\n"
            f"R1 in out {self.resistance_ohm:.17g}\n"
            f"C1 out 0 {self.capacitance_f:.17g} IC=0\n"
            f".tran {self.stop / self.steps:.17g} {self.stop:.17g} UIC\n"
            ".end\n"
        ).encode("ascii")


class SpiceResult(Contract):
    final_v: float
    steps: int = Field(ge=200, le=5000)
    waveform: list[tuple[float, float]] = Field(min_length=2, max_length=101)


class SpiceWireResult(Contract):
    exit_code: int
    stdout: str = Field(max_length=8192)
    stderr: str = Field(max_length=512)


@dataclass(frozen=True)
class Verification:
    accepted: bool
    expected_v: float
    tolerance_v: float


async def _bounded_read(stream: asyncio.StreamReader | None, size: int) -> bytes:
    if stream is None:
        raise ExecutionError("simulator pipe missing")
    try:
        return await stream.readexactly(size + 1)
    except asyncio.IncompleteReadError as exc:
        return exc.partial


async def simulate(spec: SpiceInput) -> SpiceWireResult:
    # The fixed worker command and source path belong to the package.
    worker = Path(__file__).with_name("spice_worker.py").resolve()
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if "SYSTEMROOT" in os.environ else {}
    with tempfile.TemporaryDirectory(prefix="eng-harness-rc-") as directory:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(worker),
            cwd=directory,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=8192,
        )
        try:
            if process.stdin is None:
                raise ExecutionError("simulator input pipe missing")
            process.stdin.write(spec.netlist())
            await process.stdin.drain()
            process.stdin.close()
            stdout, stderr = await asyncio.gather(
                _bounded_read(process.stdout, 8192), _bounded_read(process.stderr, 512)
            )
            if len(stdout) > 8192 or len(stderr) > 512:
                raise ExecutionError("simulator output exceeded limit")
            code = await process.wait()
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        return SpiceWireResult(
            exit_code=code, stdout=stdout.decode("ascii"), stderr=stderr.decode("ascii")
        )


def parse(wire: SpiceWireResult) -> SpiceResult:
    if wire.exit_code != 0:
        raise ExecutionError("simulator exited unsuccessfully")
    try:
        return SpiceResult.model_validate_json(wire.stdout)
    except ValidationError as exc:
        raise ExecutionError("simulator result schema failed") from exc


def verify(spec: SpiceInput, result: SpiceResult) -> Verification:
    expected = -spec.voltage_v * math.expm1(-spec.time_constants)
    limit = 0.01 * spec.voltage_v
    initial, final = result.waveform[0], result.waveform[-1]
    monotonic = all(
        t0 < t1 and 0 <= v0 <= v1 <= spec.voltage_v
        for (t0, v0), (t1, v1) in zip(result.waveform[:-1], result.waveform[1:], strict=True)
    )
    return Verification(
        accepted=(
            result.steps == spec.steps
            and initial == (0, 0)
            and math.isclose(final[0], spec.stop, rel_tol=1e-12)
            and final[1] == result.final_v
            and monotonic
            and abs(result.final_v - expected) <= limit
        ),
        expected_v=expected,
        tolerance_v=limit,
    )
