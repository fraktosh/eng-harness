"""Read components out of a ``.kicad_sch`` file."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from eng_harness.errors import KicadError
from eng_harness.kicad.sexpr import (
    Node,
    args,
    child,
    children,
    parse,
    property_of,
    text_of,
)

#: Reference prefixes for symbols that legitimately carry no footprint.
_POWER_PREFIXES = ("#PWR", "#FLG", "#GND", "#VCC")


#: Property names a schematic may use for the orderable part number, most specific first.
MPN_KEYS = (
    "MPN",
    "Manufacturer Part Number",
    "Mfr. Part Number",
    "Mfr Part Number",
    "Part Number",
)


@dataclass(frozen=True)
class Component:
    """One placed symbol."""

    reference: str
    value: str
    lib_id: str
    footprint: str
    unit: int = 1
    #: Every ``(property "key" "value")`` on the symbol, so callers can ask for MPN and friends.
    properties: dict[str, str] = field(default_factory=dict)

    @property
    def mpn(self) -> str | None:
        """The manufacturer part number, if the schematic carries one.

        Deliberately not derived from ``Value``: "10k" is not a part number, and treating it as
        one would turn a good check into a stream of false positives.
        """
        lowered = {key.lower(): value for key, value in self.properties.items()}
        for key in MPN_KEYS:
            found = lowered.get(key.lower())
            if found and found.strip():
                return found.strip()
        return None

    @property
    def synthetic(self) -> bool:
        """True for power flags and global labels, which have no footprint by design."""
        return self.reference.upper().startswith(_POWER_PREFIXES) or self.lib_id.startswith(
            "power:"
        )


@dataclass(frozen=True)
class Schematic:
    """A parsed schematic."""

    path: Path
    version: str
    components: tuple[Component, ...]

    def by_reference(self) -> dict[str, Component]:
        return {component.reference: component for component in self.components}


def read(path: Path) -> Schematic:
    """Parse ``path`` and return its components."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise KicadError(f"{path}: no such file") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise KicadError(f"{path}: {exc}") from exc
    forms = parse(text)
    if not forms:
        raise KicadError(f"{path}: the file is empty")
    root = next((form for form in forms if isinstance(form, list)), None)
    if root is None or not _is_schematic(root):
        raise KicadError(f"{path}: not a KiCad schematic (no 'kicad_sch' form)")

    components: list[Component] = []
    for form in children(root, "symbol"):
        component = _component(form)
        if component is not None:
            components.append(component)
    return Schematic(path=path, version=_version(root), components=tuple(components))


def _is_schematic(root: Node) -> bool:
    if not isinstance(root, list) or not root:
        return False
    return text_of(root[0]) in {"kicad_sch", "kicad_symbol_lib"}


def _version(root: Node) -> str:
    version = child(root, "version")
    tokens = args(version) if version is not None else []
    return tokens[0] if tokens else ""


def _component(form: Node) -> Component | None:
    library_id = child(form, "lib_id")
    tokens = args(library_id) if library_id is not None else []
    if not tokens:
        return None
    lib_id = tokens[0]
    unit_node = child(form, "unit")
    unit_tokens = args(unit_node) if unit_node is not None else []
    try:
        unit = int(unit_tokens[0]) if unit_tokens else 1
    except ValueError:
        unit = 1
    return Component(
        reference=property_of(form, "Reference") or "?",
        value=property_of(form, "Value") or "",
        lib_id=lib_id,
        footprint=property_of(form, "Footprint") or "",
        unit=unit,
        properties=_properties(form),
    )


def _properties(form: Node) -> dict[str, str]:
    """Every ``(property "key" "value")`` pair on one symbol."""
    collected: dict[str, str] = {}
    for candidate in children(form, "property"):
        fields = args(candidate)
        if len(fields) >= 2:
            collected[fields[0]] = fields[1]
    return collected
