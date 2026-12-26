"""Checks that stop a schematic from naming parts that do not exist.

The rule this module exists for: a symbol or footprint reference is valid only if the installed
KiCad libraries contain it. There is no auto-fill, no "close enough" and no silent repair — a
missing part is an error, and the fix is a real name from the index.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum

from eng_harness.kicad.library import LibraryIndex
from eng_harness.kicad.schematic import Component, Schematic


class Severity(Enum):
    """How much a problem matters."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Problem:
    """One finding, tied to a component where possible."""

    severity: Severity
    code: str
    message: str
    reference: str | None = None


@dataclass(frozen=True)
class Report:
    """Every finding for one schematic."""

    problems: tuple[Problem, ...]
    components: int

    @property
    def errors(self) -> tuple[Problem, ...]:
        return tuple(p for p in self.problems if p.severity is Severity.ERROR)

    @property
    def warnings(self) -> tuple[Problem, ...]:
        return tuple(p for p in self.problems if p.severity is Severity.WARNING)

    @property
    def ok(self) -> bool:
        return not self.errors


def check(schematic: Schematic, index: LibraryIndex) -> Report:
    """Check every component against ``index`` and the schematic's own consistency."""
    problems: list[Problem] = []
    if index.empty:
        problems.append(
            Problem(
                Severity.ERROR,
                "no-libraries",
                "no KiCad libraries were found, so no part can be verified; install KiCad or set "
                "KICAD_SYMBOL_DIR and KICAD_FOOTPRINT_DIR",
            )
        )

    for component in schematic.components:
        problems.extend(_check_component(component, index))
    problems.extend(_check_duplicates(schematic.components))
    return Report(tuple(problems), len(schematic.components))


def _check_component(component: Component, index: LibraryIndex) -> list[Problem]:
    problems: list[Problem] = []
    reference = component.reference

    if not index.empty and not index.has_symbol(component.lib_id):
        suggestions = index.suggest_symbol(component.lib_id)
        problems.append(
            Problem(
                Severity.ERROR,
                "unknown-symbol",
                _not_found(component.lib_id, "symbol", suggestions),
                reference,
            )
        )
    if component.synthetic:
        return problems

    footprint = component.footprint.strip()
    if not footprint:
        problems.append(
            Problem(
                Severity.WARNING,
                "missing-footprint",
                f"{reference} has no footprint assigned, so it cannot be placed on a board",
                reference,
            )
        )
    elif not index.empty and not index.has_footprint(footprint):
        suggestions = index.suggest_footprint(footprint)
        problems.append(
            Problem(
                Severity.ERROR,
                "unknown-footprint",
                _not_found(footprint, "footprint", suggestions),
                reference,
            )
        )
    if not component.value.strip():
        problems.append(
            Problem(
                Severity.WARNING,
                "empty-value",
                f"{reference} has no value, so a simulation or BOM would be ambiguous",
                reference,
            )
        )
    return problems


def _not_found(name: str, kind: str, suggestions: list[str]) -> str:
    text = f"{kind} '{name}' is not in the installed KiCad libraries"
    if suggestions:
        text += "; closest real names: " + ", ".join(suggestions)
    else:
        text += "; search for a real one with `eng-harness kicad "
        text += "symbols" if kind == "symbol" else "footprints"
        text += "`"
    return text


def _check_duplicates(components: tuple[Component, ...]) -> list[Problem]:
    counts = Counter(component.reference for component in components)
    return [
        Problem(
            Severity.ERROR,
            "duplicate-reference",
            f"reference {reference} is used {count} times",
            reference,
        )
        for reference, count in sorted(counts.items())
        if count > 1 and reference not in ("?", "")
    ]
