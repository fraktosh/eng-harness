"""The analog path: validation, raw parsing, closed-form checks, and the real simulator."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from typer.testing import CliRunner

from eng_harness import analog
from eng_harness.analog import designs, netlist, rawfile, units
from eng_harness.cli.main import app
from eng_harness.errors import (
    ConfigError,
    NetlistError,
    SimulationError,
    SpiceOutputError,
    ToolMissingError,
)

HAS_NGSPICE = analog.locate() is not None
needs_ngspice = pytest.mark.skipif(not HAS_NGSPICE, reason="ngspice is not installed")

GOOD = "* rc lowpass\nR1 in out 1k\nC1 out 0 100n\nV1 in 0 DC 1 AC 1\n.ac dec 20 1 1meg\n.end\n"


# ------------------------------------------------------------------ netlist


def test_accepts_a_plain_analog_deck() -> None:
    parsed = netlist.validate(GOOD)
    assert parsed.devices == 3
    assert parsed.analyses == ("ac",)
    assert "out" in parsed.nodes
    assert parsed.dangling_nodes() == []


def test_normalises_windows_line_endings() -> None:
    parsed = netlist.validate(GOOD.replace("\n", "\r\n"))
    assert "\r" not in parsed.text


@pytest.mark.parametrize(
    "deck",
    [
        pytest.param("* x\n.include /etc/passwd\nR1 a 0 1k\n.op\n.end\n", id="include"),
        pytest.param("* x\n.inc secrets\nR1 a 0 1k\n.op\n.end\n", id="inc"),
        pytest.param("* x\n.lib models.tt\nR1 a 0 1k\n.op\n.end\n", id="lib"),
        pytest.param("* x\n.control\nshell rm -rf /\n.endc\nR1 a 0 1k\n.op\n.end\n", id="control"),
        pytest.param("* x\nR1 a 0 1k\n.op\n!rm -rf /\n.end\n", id="bang"),
        pytest.param("* x\nR1 a 0 1k\nB1 b 0 V=system('id')\n.op\n.end\n", id="system"),
        pytest.param("* x\nR1 a 0 1k\nB1 b 0 V=exec('id')\n.op\n.end\n", id="exec"),
    ],
)
def test_refuses_host_access_and_shell_escapes(deck: str) -> None:
    with pytest.raises(NetlistError):
        netlist.validate(deck)


@pytest.mark.parametrize(
    "deck",
    [
        pytest.param("* only a title\n", id="no-end"),
        pytest.param("* no analysis\nR1 a 0 1k\n.end\n", id="no-analysis"),
        pytest.param("* no devices\n.op\n.end\n", id="no-devices"),
        pytest.param("   \n", id="empty"),
        pytest.param("* x\nR1 a 0 1k\n.mystery\n.op\n.end\n", id="unknown-card"),
        pytest.param("* x\nR1 a 0 1k\n.op\n.end\n\x00\n", id="control-character"),
    ],
)
def test_refuses_malformed_decks(deck: str) -> None:
    with pytest.raises(NetlistError):
        netlist.validate(deck)


def test_bounds_the_device_count() -> None:
    deck = "* big\n" + "".join(f"R{i} a 0 1k\n" for i in range(netlist.MAX_DEVICES + 1))
    with pytest.raises(NetlistError, match="devices"):
        netlist.validate(deck + ".op\n.end\n")


def test_bounds_the_deck_size() -> None:
    padding = "* " + "x" * (netlist.MAX_BYTES + 1)
    with pytest.raises(NetlistError, match="bytes is the limit"):
        netlist.validate(padding)


def test_dangling_nodes_are_reported_not_fatal() -> None:
    parsed = netlist.validate("* x\nV1 in 0 DC 1\nR1 in mid 1k\n.op\n.end\n")
    assert "mid" in parsed.dangling_nodes()


def test_subcircuit_pins_count_as_nodes() -> None:
    deck = "* x\nX1 a b c div2\n.subckt div2 p q r\nR1 p q 1k\nR2 q r 1k\n.ends\n.op\n.end\n"
    parsed = netlist.validate(deck)
    assert {"a", "b", "c"} <= set(parsed.nodes)


# ------------------------------------------------------------------ values


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1000", 1000.0),
        ("1k", 1e3),
        ("4.7K", 4.7e3),
        ("1m", 1e-3),
        ("1meg", 1e6),
        ("2.2u", 2.2e-6),
        ("10nF", 10e-9),
        ("4.7uF", 4.7e-6),
        ("3p", 3e-12),
        ("2k2", 2.2e3),
        ("4n7", 4.7e-9),
        ("1m5", 1.5e-3),
        ("1e-3", 1e-3),
        ("-3.3", -3.3),
        (".5", 0.5),
    ],
)
def test_parses_spice_values(text: str, expected: float) -> None:
    assert units.parse_si(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "k", "1q", "abc", "1k2ohm3"])
def test_rejects_junk_values(text: str) -> None:
    with pytest.raises(ConfigError):
        units.parse_si(text)


def test_test_formats_values_with_prefixes() -> None:
    assert units.format_si(1000).startswith("1")
    assert "k" in units.format_si(1000)
    assert "n" in units.format_si(100e-9)


# ------------------------------------------------------------------ raw files


def _ascii_raw(rows: list[tuple[float, float, float]]) -> bytes:
    """One complex AC plot: frequency, then v(out) as magnitude/phase pairs."""
    text = (
        "Title: t\nPlotname: AC Analysis\nFlags: complex\n"
        f"No. Variables: 2\nNo. Points: {len(rows)}\n"
        "Variables:\n\t0\tfrequency\tfrequency\n\t1\tv(out)\tvoltage\nValues:\n"
    )
    for index, (frequency, re, im) in enumerate(rows):
        text += f"{index}\t{frequency:.9e},0.000000000e+00\n"
        text += f"{index}\t{re:.9e},{im:.9e}\n"
    return text.encode()


def test_parses_an_ascii_complex_plot() -> None:
    plot = rawfile.parse(_ascii_raw([(1.0, 1.0, 0.0), (1e3, 0.7071068, -0.7071068)]))
    assert plot.points == 2
    assert plot.complex
    assert plot.variables == ("frequency", "v(out)")
    out = plot.series("v(out)")
    assert out is not None
    assert out[0].magnitude == pytest.approx(1.0)
    assert out[1].phase_deg == pytest.approx(-45.0)


def test_parses_the_binary_marker_ngspice_actually_writes() -> None:
    header = (
        b"Title: t\nPlotname: AC Analysis\nFlags: complex\nNo. Variables: 2\nNo. Points: 2\n"
        b"Variables:\n\t0\tfrequency\tfrequency\tgrid=3\n\t1\tv(out)\tvoltage\nBinary:\n"
    )
    payload = b"".join(
        struct.pack("<d", value)
        for value in (1.0, 0.0, 0.70710678, -0.70710678, 1e3, 0.0, 0.01, -0.01)
    )
    plot = rawfile.parse(header + payload)
    assert plot.points == 2
    assert not plot.ascii
    out = plot.series("v(out)")
    assert out is not None
    assert out[0].magnitude == pytest.approx(1.0)
    assert plot.series("frequency")[1].re == pytest.approx(1e3)  # type: ignore[index]


def test_parses_a_binary_real_plot() -> None:
    header = (
        b"Title: t\nPlotname: Transient Analysis\nFlags: real\nNo. Variables: 2\nNo. Points: 2\n"
        b"Variables:\n\t0\ttime\ttime\n\t1\tv(out)\tvoltage\nBinary:\n"
    )
    payload = b"".join(struct.pack("<d", v) for v in (0.0, 0.0, 1e-3, 0.5))
    plot = rawfile.parse(header + payload)
    assert plot.real_series("v(out)") == pytest.approx([0.0, 0.5])


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b"no header here\n", id="no-marker"),
        pytest.param(_ascii_raw([(1.0, 1.0, 0.0)])[:-40], id="truncated-ascii"),
        pytest.param(
            b"Title: t\nFlags: real\nNo. Variables: 1\nNo. Points: 4\n"
            b"Variables:\n\t0\tv(out)\tvoltage\nBinary:\n\x00\x01",
            id="short-binary",
        ),
    ],
)
def test_refuses_unreadable_raw_files(raw: bytes) -> None:
    with pytest.raises(SpiceOutputError):
        rawfile.parse(raw)


def test_operating_point_single_value() -> None:
    raw = (
        b"Title: op\nPlotname: Operating Point\nFlags: real\nNo. Variables: 1\nNo. Points: 1\n"
        b"Variables:\n\t0\tv(out)\tvoltage\nBinary:\n" + struct.pack("<d", 1.5)
    )
    plot = rawfile.parse(raw)
    assert plot.single("v(out)") == pytest.approx(1.5)
    assert plot.single("v(missing)") is None


# ------------------------------------------------------------------ designs


def test_every_family_is_registered_and_described() -> None:
    for family in designs.families():
        assert designs.DESIGNS[family.family] is family
        assert family.parameters
        assert family.summary


def test_build_rejects_unknown_and_missing_parameters() -> None:
    assert designs.build("rc_lowpass", {"r": 1e3, "c": 1e-6}).family == "rc_lowpass"
    with pytest.raises(ConfigError, match="no parameter"):
        designs.build("rc_lowpass", {"r": 1e3, "c": 1e-6, "bogus": 1})
    with pytest.raises(ConfigError, match="needs"):
        designs.build("rc_lowpass", {"r": 1e3})
    with pytest.raises(ConfigError, match="unknown circuit family"):
        designs.build("nope", {})


def test_closed_form_values_match_the_textbook() -> None:
    rc = designs.build("rc_lowpass", {"r": 1e3, "c": 1e-6})
    assert rc.netlist().count(".ac") == 1
    divider = designs.build("resistor_divider", {"r1": 1e3, "r2": 1e3, "vin": 10})
    assert divider.expected == pytest.approx(5.0)  # type: ignore[attr-defined]
    amp = designs.build("inverting_amp", {"rin": 1e3, "rf": 10e3, "vin": 0.5})
    assert amp.expected == pytest.approx(-5.0)  # type: ignore[attr-defined]
    sk = designs.build("sallen_key", {"r1": 1e3, "r2": 1e3, "c1": 100e-9, "c2": 100e-9})
    assert sk.f0 == pytest.approx(1591.549, rel=1e-6)  # type: ignore[attr-defined]
    assert sk.q == pytest.approx(0.5)  # type: ignore[attr-defined]


def test_corner_detection_interpolates_the_3db_point() -> None:
    fc = 1591.5494309189535
    rows = [
        (frequency, 1.0 / (1.0 + (frequency / fc) ** 2) ** 0.5, 0.0)
        for frequency in (1.0, 10.0, 100.0, 1e3, 1e4)
    ]
    plot = rawfile.parse(_ascii_raw(rows))
    measured = designs.corner_frequency(plot, "v(out)")
    assert measured is not None
    assert measured == pytest.approx(fc, rel=0.02)


def test_a_flat_plot_has_no_corner() -> None:
    plot = rawfile.parse(_ascii_raw([(1.0, 1.0, 0.0), (10.0, 1.0, 0.0), (100.0, 1.0, 0.0)]))
    assert designs.corner_frequency(plot, "v(out)") is None


def test_a_wrong_result_is_rejected() -> None:
    divider = designs.build("resistor_divider", {"r1": 1e3, "r2": 1e3, "vin": 10})
    plot = rawfile.parse(_ascii_raw([(0.0, 7.5, 0.0)]))
    verification = divider.verify(plot)
    assert not verification.accepted
    assert verification.checks[0].relative_error > 0.1


# ------------------------------------------------------------------ the real simulator


def test_missing_binary_reports_install_hints(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ENG_HARNESS_NGSPICE", str(tmp_path / "absent"))
    monkeypatch.setattr(analog.ngspice.shutil, "which", lambda _name: None)
    assert analog.locate() is None
    with pytest.raises(ToolMissingError, match="install"):
        analog.run_netlist(netlist.validate(GOOD))


@needs_ngspice
def test_rc_lowpass_matches_the_closed_form_on_the_real_solver() -> None:
    design = designs.build("rc_lowpass", {"r": 1e3, "c": 100e-9})
    run, verification = analog.simulate(design)
    assert run.plot.points > 100
    assert verification.accepted, verification.checks
    corner = verification.checks[0]
    assert corner.expected == pytest.approx(1591.549, abs=0.01)
    assert corner.relative_error < 0.02


@needs_ngspice
@pytest.mark.parametrize(
    ("family", "params"),
    [
        ("rc_lowpass", {"r": 4.7e3, "c": 10e-9}),
        ("resistor_divider", {"r1": 1e3, "r2": 2.2e3, "vin": 12.0}),
        ("inverting_amp", {"rin": 2.2e3, "rf": 22e3, "vin": 0.25}),
        ("sallen_key", {"r1": 1e3, "r2": 1e3, "c1": 10e-9, "c2": 4.7e-9}),
    ],
)
def test_every_family_verifies_against_the_real_solver(
    family: str, params: dict[str, float]
) -> None:
    _, verification = analog.simulate(designs.build(family, params))
    assert verification.accepted, verification.checks


@needs_ngspice
def test_a_singular_matrix_is_a_failure_not_a_result() -> None:
    # A current source into a node whose only DC path is a capacitor: ngspice exits 0, prints a
    # warning, and still writes a plot. Those numbers are not a solution and must not be reported.
    deck = netlist.validate("* floating current source\nI1 0 mid DC 1u\nC1 mid 0 1u\n.op\n.end\n")
    with pytest.raises(SimulationError, match="singular matrix"):
        analog.run_netlist(deck)


# ------------------------------------------------------------------ CLI


def test_cli_spice_check_and_families(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["spice", "families"])
    assert result.exit_code == 0
    assert "rc_lowpass" in result.stdout

    deck = tmp_path / "good.cir"
    deck.write_text(GOOD, encoding="utf-8")
    result = runner.invoke(app, ["spice", "check", str(deck)])
    assert result.exit_code == 0
    assert "3 devices" in result.stdout


def test_cli_rejects_a_dangerous_deck(tmp_path: Path) -> None:
    deck = tmp_path / "bad.cir"
    deck.write_text("* x\n.include /etc/passwd\nR1 a 0 1k\n.op\n.end\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["spice", "check", str(deck)])
    assert result.exit_code == 1
    assert isinstance(result.exception, NetlistError)
    assert "refused" in str(result.exception)


def test_cli_design_reports_a_failure_as_exit_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No simulator: the command must fail loudly, not pretend it verified anything.
    monkeypatch.setenv("ENG_HARNESS_NGSPICE", "/nonexistent/ngspice")
    monkeypatch.setattr(analog.ngspice.shutil, "which", lambda _name: None)
    result = CliRunner().invoke(
        app, ["spice", "design", "rc_lowpass", "--param", "r=1k", "--param", "c=100n"]
    )
    assert result.exit_code == 1
    assert isinstance(result.exception, ToolMissingError)
    assert "not installed" in str(result.exception)


def test_cli_doctor_reports_both_tools() -> None:
    result = CliRunner().invoke(app, ["doctor", "--json"])
    assert "ngspice" in result.stdout
    assert "kicad-cli" in result.stdout
