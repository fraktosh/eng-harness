"""A bounded, standalone worker for one generated RC transient netlist."""

from __future__ import annotations

import json
import math
import re
import sys

_NUMBER = r"([0-9.eE+-]{1,29})"
_NETLIST = re.compile(
    r"\* eng-harness RC transient format=1\n"
    rf"V1 in 0 DC {_NUMBER}\n"
    rf"R1 in out {_NUMBER}\n"
    rf"C1 out 0 {_NUMBER} IC=0\n"
    rf"\.tran {_NUMBER} {_NUMBER} UIC\n"
    r"\.end\n"
)


def limits() -> None:
    if sys.platform == "win32":
        return
    import resource

    for name, ceiling in (
        ("RLIMIT_CPU", 2),
        ("RLIMIT_AS", 256 * 1024 * 1024),
        ("RLIMIT_NOFILE", 32),
        ("RLIMIT_FSIZE", 64 * 1024),
        ("RLIMIT_NPROC", 0),
        ("RLIMIT_CORE", 0),
    ):
        if hasattr(resource, name) and (name != "RLIMIT_AS" or sys.platform != "darwin"):
            flag = getattr(resource, name)
            _, hard = resource.getrlimit(flag)
            limit = min(ceiling, hard) if hard != resource.RLIM_INFINITY else ceiling
            resource.setrlimit(flag, (limit, limit))


def solve(netlist: str) -> dict[str, object]:
    match = _NETLIST.fullmatch(netlist)
    if match is None:
        raise ValueError("RC netlist format rejected")
    voltage, resistance, capacitance, dt, stop = map(float, match.groups())
    if not (0 < voltage <= 50 and 1 <= resistance <= 1e7 and 1e-12 <= capacitance <= 1):
        raise ValueError("RC parameter outside bounds")
    tau = resistance * capacitance
    if not (0 < dt / tau <= 0.05 and 0.05 <= stop / tau <= 10.0000001):
        raise ValueError("RC time range rejected")
    steps = round(stop / dt)
    if not (200 <= steps <= 5000 and math.isclose(stop, steps * dt, rel_tol=1e-12)):
        raise ValueError("invalid number of steps")
    value = 0.0
    stride = (steps + 99) // 100
    waveform = [[0.0, 0.0]]
    for step in range(1, steps + 1):
        value += (voltage - value) * dt / tau
        if step % stride == 0 or step == steps:
            waveform.append([step * dt, value])
    return {"final_v": value, "steps": steps, "waveform": waveform}


if __name__ == "__main__":
    limits()
    try:
        print(json.dumps(solve(sys.stdin.buffer.read(1025).decode("ascii")), allow_nan=False))
    except (ValueError, OverflowError):
        print("RC netlist rejected", file=sys.stderr)
        sys.exit(2)
