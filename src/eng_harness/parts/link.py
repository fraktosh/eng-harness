"""Check a schematic's part numbers against the catalog.

The KiCad gate proves a symbol and a footprint exist. It cannot know whether the *orderable* part
exists, because a schematic can name a real symbol and a part number that was never made. This
module closes that gap: each manufacturer part number is resolved against DigiKey, and the three
outcomes are kept apart — found, absent from the catalog, and not checkable because the API was
unreachable.
"""

from __future__ import annotations

from dataclasses import dataclass

from eng_harness.kicad.checks import Problem, Severity
from eng_harness.kicad.schematic import Schematic
from eng_harness.parts.backends import Backend
from eng_harness.parts.digikey import Part, PartNotFound, PartsError


@dataclass(frozen=True)
class Lookup:
    """What the catalog said about one reference, or why it could not say."""

    reference: str
    mpn: str
    part: Part | None = None
    error: str | None = None

    @property
    def found(self) -> bool:
        return self.part is not None


def check_parts(
    schematic: Schematic, client: Backend
) -> tuple[tuple[Lookup, ...], tuple[Problem, ...]]:
    """Resolve every MPN in ``schematic``, returning the lookups and the problems.

    One query per distinct part number: a board with ten 100 nF capacitors asks once. A network or
    credential failure stops the sweep and reports itself once, because repeating the same failure
    per component would bury it.
    """
    lookups: list[Lookup] = []
    problems: list[Problem] = []
    cache: dict[str, Part | str] = {}

    for component in schematic.components:
        if component.synthetic:
            continue
        mpn = component.mpn
        if mpn is None:
            problems.append(
                Problem(
                    Severity.WARNING,
                    "unverified-part",
                    f"{component.reference} carries no MPN, so the catalog cannot confirm it",
                    component.reference,
                )
            )
            continue
        cached = cache.get(mpn)
        if isinstance(cached, str):
            lookups.append(Lookup(component.reference, mpn, error=cached))
            problems.append(Problem(Severity.ERROR, "unknown-mpn", cached, component.reference))
            continue
        if cached is not None:
            lookups.append(Lookup(component.reference, mpn, part=cached))
            continue
        try:
            part = client.product(mpn)
        except PartNotFound as exc:
            message = str(exc)
            cache[mpn] = message
            lookups.append(Lookup(component.reference, mpn, error=message))
            problems.append(Problem(Severity.ERROR, "unknown-mpn", message, component.reference))
            continue
        except PartsError as exc:
            # One honest interruption beats a page of identical errors.
            problems.append(
                Problem(
                    Severity.ERROR,
                    "parts-unavailable",
                    f"the catalog could not be queried, so no MPN is confirmed: {exc}",
                    None,
                )
            )
            return tuple(lookups), tuple(problems)
        cache[mpn] = part
        lookups.append(Lookup(component.reference, mpn, part=part))

    return tuple(lookups), tuple(problems)


def summarize(lookups: tuple[Lookup, ...]) -> str:
    """One line about the sweep, for a report."""
    found = sum(1 for lookup in lookups if lookup.found)
    return f"{found} of {len(lookups)} MPNs found in the catalog"
