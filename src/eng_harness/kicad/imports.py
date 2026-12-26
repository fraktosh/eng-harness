"""Import a symbol or footprint file that was downloaded from an EDA source.

SnapEDA, Ultra Librarian and SamacSys hand out real ``.kicad_sym`` and ``.kicad_mod`` files
through a browser; this module is the other half of that flow. The file is parsed before it is
installed, named from its own contents, and then reported by its library id so the KiCad gate can
check a schematic against it. A file that does not parse is refused rather than copied.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from eng_harness.errors import KicadError
from eng_harness.kicad.sexpr import Atom, Str, parse, symbol_names


class Kind(Enum):
    """What kind of library file was imported."""

    SYMBOL = "symbol"
    FOOTPRINT = "footprint"

    @property
    def suffix(self) -> str:
        return ".kicad_sym" if self is Kind.SYMBOL else ".kicad_mod"


@dataclass(frozen=True)
class Imported:
    """A library file that is now installed and parseable."""

    kind: Kind
    path: Path
    #: Library id a schematic would use, e.g. ``SnapEDA:LM358``.
    library_id: str
    #: Symbol names, for a symbol library.
    names: tuple[str, ...] = ()

    def summary(self) -> str:
        return f"{self.library_id} -> {self.path}"


def detect(path: Path) -> Kind:
    """Guess the kind from the extension, or the first form in the file."""
    if path.suffix == ".kicad_sym":
        return Kind.SYMBOL
    if path.suffix == ".kicad_mod":
        return Kind.FOOTPRINT
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise KicadError(f"{path}: {exc.strerror}") from exc
    for form in parse(text):
        head = (
            form[0].value if isinstance(form, list) and form and isinstance(form[0], Atom) else None
        )
        if head == "kicad_symbol_lib":
            return Kind.SYMBOL
        if head == "footprint" or head == "module":
            return Kind.FOOTPRINT
    raise KicadError(f"{path}: neither a KiCad symbol library nor a footprint")


def import_file(source: Path, into: Path, *, library: str | None = None) -> Imported:
    """Copy ``source`` into ``into`` under a library name, after proving it parses."""
    if not source.is_file():
        raise KicadError(f"{source}: no such file")
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise KicadError(f"{source}: not UTF-8 text ({exc})") from exc
    kind = detect(source)
    library_name = (library or into.name or "imported").strip().replace(" ", "_")
    if not library_name:
        raise KicadError("the library needs a name")

    if kind is Kind.SYMBOL:
        names = symbol_names(text)
        if not names:
            raise KicadError(f"{source}: no symbols found, so nothing would be added")
        target = _install(source, into / f"{library_name}.kicad_sym")
        return Imported(kind, target, f"{library_name}:{names[0]}", names)

    forms = parse(text)
    footprint = next(
        (
            form
            for form in forms
            if isinstance(form, list)
            and form
            and isinstance(form[0], Atom)
            and form[0].value == "footprint"
        ),
        None,
    )
    if footprint is None:
        raise KicadError(f"{source}: not a KiCad footprint module")
    _, *arguments = footprint
    first = arguments[0] if arguments else None
    name = first.value if isinstance(first, Atom | Str) else source.stem
    target = _install(source, into / f"{library_name}.pretty" / f"{name}.kicad_mod")
    return Imported(kind, target, f"{library_name}:{name}")


def _install(source: Path, target: Path) -> Path:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    except OSError as exc:
        raise KicadError(f"{target}: {exc.strerror or exc}") from exc
    return target


def library_hint(into: Path) -> str:
    """The environment variable that makes the KiCad gate see an imported library."""
    absolute = into.resolve()
    return (
        "point KiCad at the imported library, then re-run the check:\n"
        f"  export KICAD_SYMBOL_DIR={absolute}\n"
        f"  export KICAD_FOOTPRINT_DIR={absolute}\n"
        "  eng-harness kicad check board.kicad_sch --refresh"
    )
