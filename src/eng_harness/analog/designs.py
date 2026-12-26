"""Analog design families: synthesize a deck, run it, and check it against the closed form.

This is the part that makes a simulation mean something. ngspice says what the solver produced;
the expected value here comes from the textbook formula for the same circuit, computed
independently. A design passes only when both agree inside tolerance.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

from eng_harness.analog.rawfile import Plot
from eng_harness.analog.units import format_si, with_unit
from eng_harness.errors import ConfigError

TAU = math.tau


@dataclass(frozen=True)
class Check:
    """One verified quantity."""

    name: str
    measured: float
    expected: float
    tolerance: float
    unit: str = ""

    @property
    def passed(self) -> bool:
        return abs(self.measured - self.expected) <= self.tolerance

    @property
    def relative_error(self) -> float:
        return (
            0.0 if self.expected == 0 else abs(self.measured - self.expected) / abs(self.expected)
        )


@dataclass(frozen=True)
class Verification:
    """The verdict for one design."""

    family: str
    checks: tuple[Check, ...]

    @property
    def accepted(self) -> bool:
        return bool(self.checks) and all(check.passed for check in self.checks)


class Circuit:
    """A topology that can be synthesized as a deck and checked without the simulator."""

    family: ClassVar[str] = ""
    summary: ClassVar[str] = ""
    parameters: ClassVar[tuple[str, ...]] = ()

    def netlist(self) -> str:
        raise NotImplementedError

    def measure(self, plot: Plot) -> tuple[Check, ...]:
        raise NotImplementedError

    def verify(self, plot: Plot) -> Verification:
        return Verification(self.family, self.measure(plot))


@dataclass(frozen=True)
class RcLowpass(Circuit):
    """First-order RC low-pass; the corner is ``1/(2πRC)``."""

    r: float
    c: float

    family: ClassVar[str] = "rc_lowpass"
    summary: ClassVar[str] = "first-order RC low-pass; corner 1/(2πRC)"
    parameters: ClassVar[tuple[str, ...]] = ("r", "c")

    @property
    def corner(self) -> float:
        return 1.0 / (TAU * self.r * self.c)

    def netlist(self) -> str:
        f0 = self.corner
        return (
            "* eng-harness: rc_lowpass\n"
            "V1 in 0 DC 0 AC 1\n"
            f"R1 in out {self.r:.9e}\n"
            f"C1 out 0 {self.c:.9e}\n"
            f".ac dec 50 {max(f0 / 1000, 1e-3):.9e} {f0 * 1000:.9e}\n"
            ".end\n"
        )

    def measure(self, plot: Plot) -> tuple[Check, ...]:
        expected = self.corner
        measured = corner_frequency(plot, "v(out)")
        if measured is None:
            return (Check("corner frequency", math.nan, expected, 0.0, "Hz"),)
        return (Check("corner frequency", measured, expected, 0.02 * expected, "Hz"),)


@dataclass(frozen=True)
class ResistorDivider(Circuit):
    """Two-resistor divider; ``Vout = Vin·R2/(R1+R2)``."""

    r1: float
    r2: float
    vin: float

    family: ClassVar[str] = "resistor_divider"
    summary: ClassVar[str] = "two-resistor divider; Vout = Vin·R2/(R1+R2)"
    parameters: ClassVar[tuple[str, ...]] = ("r1", "r2", "vin")

    @property
    def expected(self) -> float:
        return self.vin * self.r2 / (self.r1 + self.r2)

    def netlist(self) -> str:
        return (
            "* eng-harness: resistor_divider\n"
            f"V1 in 0 DC {self.vin:.9e}\n"
            f"R1 in out {self.r1:.9e}\n"
            f"R2 out 0 {self.r2:.9e}\n"
            ".op\n"
            ".end\n"
        )

    def measure(self, plot: Plot) -> tuple[Check, ...]:
        expected = self.expected
        measured = plot.single("v(out)")
        return (
            Check(
                "output voltage",
                math.nan if measured is None else measured,
                expected,
                0.005 * abs(expected),
                "V",
            ),
        )


@dataclass(frozen=True)
class InvertingAmp(Circuit):
    """Inverting amplifier with an ideal op-amp; gain ``-Rf/Rin``."""

    rin: float
    rf: float
    vin: float

    family: ClassVar[str] = "inverting_amp"
    summary: ClassVar[str] = "inverting op-amp; gain = -Rf/Rin"
    parameters: ClassVar[tuple[str, ...]] = ("rin", "rf", "vin")

    @property
    def expected(self) -> float:
        return -self.vin * self.rf / self.rin

    def netlist(self) -> str:
        # E1 is an ideal voltage-controlled source: out = 1e6 * (0 - v(inv)).
        return (
            "* eng-harness: inverting_amp (ideal op-amp)\n"
            f"V1 in 0 DC {self.vin:.9e}\n"
            f"Rin in inv {self.rin:.9e}\n"
            f"Rf inv out {self.rf:.9e}\n"
            "E1 out 0 0 inv 1e6\n"
            ".op\n"
            ".end\n"
        )

    def measure(self, plot: Plot) -> tuple[Check, ...]:
        expected = self.expected
        measured = plot.single("v(out)")
        return (
            Check(
                "output voltage",
                math.nan if measured is None else measured,
                expected,
                0.005 * abs(expected),
                "V",
            ),
        )


@dataclass(frozen=True)
class SallenKey(Circuit):
    """Unity-gain Sallen-Key low-pass; ``f0`` and ``Q`` come from the four components."""

    r1: float
    r2: float
    c1: float
    c2: float

    family: ClassVar[str] = "sallen_key"
    summary: ClassVar[str] = "unity-gain Sallen-Key low-pass; f0 and Q from R1,R2,C1,C2"
    parameters: ClassVar[tuple[str, ...]] = ("r1", "r2", "c1", "c2")

    @property
    def f0(self) -> float:
        return 1.0 / (TAU * math.sqrt(self.r1 * self.r2 * self.c1 * self.c2))

    @property
    def q(self) -> float:
        product = math.sqrt(self.r1 * self.r2 * self.c1 * self.c2)
        return product / (self.c2 * (self.r1 + self.r2))

    def netlist(self) -> str:
        f0 = self.f0
        return (
            "* eng-harness: sallen_key (unity gain)\n"
            "V1 in 0 DC 0 AC 1\n"
            f"R1 in n1 {self.r1:.9e}\n"
            f"R2 n1 n2 {self.r2:.9e}\n"
            f"C1 n1 out {self.c1:.9e}\n"
            f"C2 n2 0 {self.c2:.9e}\n"
            "E1 out 0 n2 out 1e6\n"
            f".ac dec 50 {max(f0 / 1000, 1e-3):.9e} {f0 * 1000:.9e}\n"
            ".end\n"
        )

    def measure(self, plot: Plot) -> tuple[Check, ...]:
        checks: list[Check] = []
        measured_f0 = corner_frequency(plot, "v(out)")
        checks.append(
            Check(
                "f0",
                math.nan if measured_f0 is None else measured_f0,
                self.f0,
                0.05 * self.f0,
                "Hz",
            )
        )
        at_f0 = magnitude_at(plot, "v(out)", self.f0)
        passband = magnitude_at(plot, "v(out)", self.f0 / 100)
        if at_f0 is not None and passband:
            checks.append(Check("gain at f0 / Q", at_f0 / passband, self.q, 0.05 * self.q))
        return tuple(checks)


#: Every family, keyed by the name used on the command line.
DESIGNS: dict[str, type[Circuit]] = {
    cls.family: cls for cls in (RcLowpass, ResistorDivider, InvertingAmp, SallenKey)
}


def build(family: str, params: Mapping[str, float]) -> Circuit:
    """Construct a design from named parameters, rejecting unknown and missing names."""
    try:
        cls = DESIGNS[family]
    except KeyError:
        known = ", ".join(sorted(DESIGNS))
        raise ConfigError(f"unknown circuit family '{family}' (choose one of: {known})") from None
    allowed = cls.parameters
    for name in params:
        if name not in allowed:
            raise ConfigError(
                f"{family} has no parameter '{name}' (parameters: {', '.join(allowed)})"
            )
    missing = [name for name in allowed if name not in params]
    if missing:
        raise ConfigError(
            f"{family} needs {', '.join('--param ' + name + '=…' for name in missing)}"
        )
    instance = cls(**{name: params[name] for name in allowed})
    return instance


def magnitude_at(plot: Plot, name: str, frequency: float) -> float | None:
    """Magnitude of ``name`` at the first frequency at or above ``frequency``."""
    axis = plot.series("frequency")
    series = plot.series(name)
    if axis is None or series is None:
        return None
    for sample, value in zip(axis, series, strict=True):
        if sample.re >= frequency:
            return value.magnitude
    return None


def corner_frequency(plot: Plot, name: str) -> float | None:
    """Interpolate where the magnitude falls to ``1/√2`` of its low-frequency value.

    Interpolation is linear in ``log10(f)``, which is what a decade sweep samples uniformly.
    """
    axis = plot.series("frequency")
    series = plot.series(name)
    if axis is None or series is None or len(axis) < 2 or len(axis) != len(series):
        return None
    passband = series[0].magnitude
    if passband <= 0:
        return None
    target = passband / math.sqrt(2)
    previous: tuple[float, float] | None = None
    for frequency, value in zip(axis, series, strict=True):
        magnitude = value.magnitude
        if magnitude <= target:
            if previous is None:
                return None
            f0, m0 = previous
            if abs(m0 - magnitude) < 1e-15:
                return frequency.re
            fraction = (m0 - target) / (m0 - magnitude)
            log_f0 = math.log10(max(f0, 1e-300))
            log_f1 = math.log10(max(frequency.re, 1e-300))
            return float(10.0 ** (log_f0 + fraction * (log_f1 - log_f0)))
        previous = (frequency.re, magnitude)
    return None


def families() -> Sequence[type[Circuit]]:
    """Every family, in a stable order."""
    return tuple(DESIGNS[name] for name in sorted(DESIGNS))


def render(check: Check) -> str:
    """One line for a check, with units, for the CLI report."""
    verdict = "pass" if check.passed else "FAIL"
    measured = with_unit(format_si(check.measured), check.unit)
    expected = with_unit(format_si(check.expected), check.unit)
    tolerance = with_unit(format_si(check.tolerance), check.unit)
    return (
        f"  {check.name:<22}{measured:>16}  "
        f"expected {expected:>16} ± {tolerance:<12}{verdict}"
    )
