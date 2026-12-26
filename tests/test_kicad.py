"""KiCad: S-expressions, the real library index, and the fabricated-part gate."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from eng_harness import kicad
from eng_harness.cli.main import app
from eng_harness.errors import KicadError, ToolMissingError
from eng_harness.kicad import checks, library, sexpr, tools
from eng_harness.kicad.checks import Severity

REAL_INDEX = library.discover()
needs_libraries = pytest.mark.skipif(REAL_INDEX.empty, reason="no KiCad libraries installed")
needs_kicad_cli = pytest.mark.skipif(tools.locate() is None, reason="kicad-cli is not installed")

SCHEMATIC = """(kicad_sch (version 20231120) (generator eeschema)
  (symbol (lib_id "Device:R") (at 100 100 0) (unit 1)
    (property "Reference" "R1" (at 0 0 0))
    (property "Value" "10k" (at 0 0 0))
    (property "Footprint" "Resistor_SMD:R_0603_1608Metric" (at 0 0 0))
  )
  (symbol (lib_id "Device:C") (at 120 100 0) (unit 1)
    (property "Reference" "C1" (at 0 0 0))
    (property "Value" "100n" (at 0 0 0))
    (property "Footprint" "Capacitor_SMD:C_0603_1608Metric" (at 0 0 0))
  )
)
"""


def write(tmp_path: Path, text: str = SCHEMATIC) -> Path:
    path = tmp_path / "board.kicad_sch"
    path.write_text(text, encoding="utf-8")
    return path


# ------------------------------------------------------------------ sexpr


def test_parses_nested_forms_and_quoted_strings() -> None:
    forms = sexpr.parse('(root (child "a b" (deep 1)) (child2 x))')
    assert len(forms) == 1
    root = forms[0]
    assert sexpr.head(root) == "root"
    kids = sexpr.children(root, "child")
    assert len(kids) == 1
    assert sexpr.args(kids[0]) == ["a b", "deep", "1"]


def test_understands_escaped_quotes() -> None:
    forms = sexpr.parse(r'(property "Value" "say \"hi\"" )')
    fields = sexpr.args(forms[0])
    assert fields == ["Value", 'say "hi"']


@pytest.mark.parametrize("text", ["(unbalanced", "closing)", '(bad "unterminated)'])
def test_rejects_unbalanced_or_unterminated_input(text: str) -> None:
    with pytest.raises(KicadError):
        sexpr.parse(text)


def test_symbol_names_ignore_nested_drawing_units() -> None:
    library_text = (
        "(kicad_symbol_lib\n"
        "  (version 20231120)\n"
        '  (symbol "R"\n'
        '    (symbol "R_0_1" (rectangle (start 0 0)))\n'
        '    (symbol "R_1_1" (pin passive line))\n'
        "  )\n"
        '  (symbol "C"\n'
        '    (symbol "C_0_1" (polyline))\n'
        "  )\n"
        ")\n"
    )
    assert sexpr.symbol_names(library_text) == ("R", "C")


# ------------------------------------------------------------------ schematic


def test_reads_components_and_properties(tmp_path: Path) -> None:
    drawing = kicad.read(write(tmp_path))
    assert drawing.version == "20231120"
    references = [component.reference for component in drawing.components]
    assert references == ["R1", "C1"]
    resistor = drawing.components[0]
    assert resistor.lib_id == "Device:R"
    assert resistor.value == "10k"
    assert resistor.footprint == "Resistor_SMD:R_0603_1608Metric"
    assert not resistor.synthetic


def test_rejects_a_file_that_is_not_a_schematic(tmp_path: Path) -> None:
    path = tmp_path / "not.kicad_sch"
    path.write_text("(kicad_pcb (version 1))", encoding="utf-8")
    with pytest.raises(KicadError, match="not a KiCad schematic"):
        kicad.read(path)


def test_reports_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(KicadError, match="no such file"):
        kicad.read(tmp_path / "absent.kicad_sch")


# ------------------------------------------------------------------ the gate


@needs_libraries
def test_a_real_schematic_passes(tmp_path: Path) -> None:
    report = checks.check(kicad.read(write(tmp_path)), REAL_INDEX)
    assert report.ok, report.problems
    assert not report.errors


@needs_libraries
def test_an_invented_symbol_is_an_error_with_real_suggestions(tmp_path: Path) -> None:
    # "Device:OpAmp_Generic" is exactly what a model writes and KiCad does not have.
    text = SCHEMATIC.replace('"Device:R"', '"Device:OpAmp_Generic"')
    path = write(tmp_path, text)
    report = checks.check(kicad.read(path), REAL_INDEX)
    assert not report.ok
    problem = next(p for p in report.errors if p.code == "unknown-symbol")
    assert "Device:OpAmp_Generic" in problem.message
    assert problem.reference == "R1"
    assert "closest real names" in problem.message


@needs_libraries
def test_an_invented_footprint_is_an_error(tmp_path: Path) -> None:
    text = SCHEMATIC.replace("Resistor_SMD:R_0603_1608Metric", "Resistor_SMD:R_0603_Made_Up")
    path = write(tmp_path, text)
    report = checks.check(kicad.read(path), REAL_INDEX)
    problem = next(p for p in report.errors if p.code == "unknown-footprint")
    assert "R_0603_Made_Up" in problem.message


@needs_libraries
def test_suggestions_are_themselves_real_names() -> None:
    suggestions = REAL_INDEX.suggest_symbol("Device:OpAmp", 3)
    assert suggestions
    assert all(REAL_INDEX.has_symbol(name) for name in suggestions)


@needs_libraries
def test_power_symbols_may_omit_a_footprint(tmp_path: Path) -> None:
    text = SCHEMATIC.replace('"Device:R"', '"power:GND"').replace('"R1"', '"#PWR01"')
    text = text.replace('(property "Footprint" "Resistor_SMD:R_0603_1608Metric" (at 0 0 0))', "")
    path = write(tmp_path, text)
    report = checks.check(kicad.read(path), REAL_INDEX)
    assert not [p for p in report.problems if p.reference == "#PWR01"]


@needs_libraries
def test_a_missing_footprint_on_a_real_part_is_a_warning(tmp_path: Path) -> None:
    text = SCHEMATIC.replace(
        '(property "Footprint" "Resistor_SMD:R_0603_1608Metric" (at 0 0 0))', ""
    )
    report = checks.check(kicad.read(write(tmp_path, text)), REAL_INDEX)
    warnings = [p for p in report.warnings if p.code == "missing-footprint"]
    assert warnings and warnings[0].reference == "R1"
    assert report.ok  # a warning does not block


@needs_libraries
def test_duplicate_references_are_errors(tmp_path: Path) -> None:
    text = SCHEMATIC.replace('"C1"', '"R1"')
    report = checks.check(kicad.read(write(tmp_path, text)), REAL_INDEX)
    assert any(problem.code == "duplicate-reference" for problem in report.errors)


def test_an_empty_index_is_never_a_pass(tmp_path: Path) -> None:
    empty = library.LibraryIndex()
    report = checks.check(kicad.read(write(tmp_path)), empty)
    assert not report.ok
    assert any(problem.code == "no-libraries" for problem in report.errors)


@needs_libraries
def test_the_index_knows_real_parts() -> None:
    assert REAL_INDEX.has_symbol("Device:R")
    assert REAL_INDEX.has_symbol("Device:C")
    assert REAL_INDEX.has_symbol("Amplifier_Operational:LM358")
    assert not REAL_INDEX.has_symbol("Device:OpAmp_Generic")
    symbols, footprints = REAL_INDEX.counts()
    assert symbols > 1000 and footprints > 1000
    assert REAL_INDEX.has_footprint("Resistor_SMD:R_0603_1608Metric")


def test_lookup_is_case_insensitive() -> None:
    index = library.LibraryIndex(symbols=frozenset({"Device:R"}))
    assert index.has_symbol("device:r")
    assert index.has_symbol("Device:R")


def test_search_prefers_short_names() -> None:
    index = library.LibraryIndex(
        symbols=frozenset({"Device:R", "Device:R_PHOTO", "Device:R_Shunt"})
    )
    assert index.search_symbols("R", 5)[0] == "Device:R"


# ------------------------------------------------------------------ kicad-cli


def test_missing_kicad_cli_reports_install_hints(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(tools.ENV_OVERRIDE, str(tmp_path / "absent"))
    monkeypatch.setattr(tools.shutil, "which", lambda _name: None)
    monkeypatch.setattr(tools, "_bundle_paths", lambda: [])
    assert tools.locate() is None
    with pytest.raises(ToolMissingError, match="install"):
        tools.erc(tmp_path / "anything.kicad_sch")


def test_netlist_format_is_validated_before_running(tmp_path: Path) -> None:
    with pytest.raises(KicadError, match="unknown netlist format"):
        tools.netlist(tmp_path / "board.kicad_sch", "not-a-format")


@needs_kicad_cli
def test_erc_runs_on_a_real_schematic(tmp_path: Path) -> None:
    report = tools.erc(write(tmp_path))
    assert isinstance(report, dict)


# ------------------------------------------------------------------ CLI


@needs_libraries
def test_cli_kicad_check_passes_and_fails_loudly(tmp_path: Path) -> None:
    runner = CliRunner()
    good = runner.invoke(app, ["kicad", "check", str(write(tmp_path))])
    assert good.exit_code == 0
    assert "ok: every part resolves" in good.stdout

    bad_path = tmp_path / "bad.kicad_sch"
    bad_path.write_text(SCHEMATIC.replace('"Device:R"', '"Device:Invented_Part"'), encoding="utf-8")
    bad = runner.invoke(app, ["kicad", "check", str(bad_path)])
    assert bad.exit_code == 1
    assert "unknown-symbol" in bad.stdout or "Invented_Part" in bad.stdout


@needs_libraries
def test_cli_symbol_search_finds_real_parts() -> None:
    result = CliRunner().invoke(app, ["kicad", "symbols", "LM358", "-n", "5"])
    assert result.exit_code == 0
    assert "LM358" in result.stdout


def test_cli_symbol_search_fails_for_a_made_up_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = CliRunner().invoke(app, ["kicad", "symbols", "zzz_not_a_symbol"])
    assert result.exit_code == 1


def test_severity_values_are_stable() -> None:
    assert Severity.ERROR.value == "error"
    assert Severity.WARNING.value == "warning"
