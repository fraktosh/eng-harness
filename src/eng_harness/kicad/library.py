"""The index of symbols and footprints that actually exist on this machine.

This is the authority the rest of the harness checks against. It is built from the KiCad
libraries installed here — never from a model's memory — so a name that is not in the index does
not exist as far as this tool is concerned.

Building the index means scanning 200 MB of symbol libraries, so the result is cached under
``.eng-harness/`` and rebuilt when a library directory changes.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from eng_harness.errors import KicadError
from eng_harness.kicad.sexpr import symbol_names

#: Index cache file, relative to the working directory unless overridden.
CACHE_PATH = ".eng-harness/kicad-index.json"
CACHE_ENV = "ENG_HARNESS_KICAD_INDEX"
#: Bumped when the cached shape changes.
CACHE_VERSION = 1
#: Environment variables KiCad itself uses to relocate its libraries.
SYMBOL_ENV = ("KICAD10_SYMBOL_DIR", "KICAD9_SYMBOL_DIR", "KICAD8_SYMBOL_DIR", "KICAD_SYMBOL_DIR")
FOOTPRINT_ENV = (
    "KICAD10_FOOTPRINT_DIR",
    "KICAD9_FOOTPRINT_DIR",
    "KICAD8_FOOTPRINT_DIR",
    "KICAD_FOOTPRINT_DIR",
)


def _platform_symbol_dirs() -> list[Path]:
    import sys

    if sys.platform == "darwin":
        return [
            Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols"),
            Path.home() / "Library/Application Support/kicad/10.0/symbols",
            Path.home() / "Library/Application Support/kicad/9.0/symbols",
            Path.home() / "Library/Application Support/kicad/8.0/symbols",
        ]
    if sys.platform.startswith("win"):
        return [Path(r"C:\Program Files\KiCad\share\kicad\symbols")]
    return [Path("/usr/share/kicad/symbols"), Path("/usr/local/share/kicad/symbols")]


def _platform_footprint_dirs() -> list[Path]:
    import sys

    if sys.platform == "darwin":
        return [
            Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"),
            Path.home() / "Library/Application Support/kicad/10.0/footprints",
            Path.home() / "Library/Application Support/kicad/9.0/footprints",
            Path.home() / "Library/Application Support/kicad/8.0/footprints",
        ]
    if sys.platform.startswith("win"):
        return [Path(r"C:\Program Files\KiCad\share\kicad\footprints")]
    return [
        Path("/usr/share/kicad/footprints"),
        Path("/usr/local/share/kicad/footprints"),
    ]


def symbol_dirs() -> list[Path]:
    """Every directory that may hold ``*.kicad_sym`` libraries."""
    extra = [Path(os.environ[name]) for name in SYMBOL_ENV if os.environ.get(name)]
    return _dedupe([*extra, *_platform_symbol_dirs()])


def footprint_dirs() -> list[Path]:
    """Every directory that may hold ``*.pretty`` footprint libraries."""
    extra = [Path(os.environ[name]) for name in FOOTPRINT_ENV if os.environ.get(name)]
    return _dedupe([*extra, *_platform_footprint_dirs()])


def _dedupe(paths: Iterable[Path]) -> list[Path]:
    seen: list[Path] = []
    for path in paths:
        if path not in seen:
            seen.append(path)
    return seen


@dataclass(frozen=True)
class LibraryIndex:
    """Resolved symbol ids (``Lib:Name``) and footprint ids."""

    symbols: frozenset[str] = frozenset()
    footprints: frozenset[str] = frozenset()
    #: Where the data came from, for the report.
    symbol_dirs: tuple[Path, ...] = ()
    footprint_dirs: tuple[Path, ...] = ()
    _symbols_lower: dict[str, str] = field(default_factory=dict, repr=False)
    _footprints_lower: dict[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "_symbols_lower", {name.lower(): name for name in sorted(self.symbols)}
        )
        object.__setattr__(
            self, "_footprints_lower", {name.lower(): name for name in sorted(self.footprints)}
        )

    def counts(self) -> tuple[int, int]:
        """``(symbols, footprints)`` known to the index."""
        return len(self.symbols), len(self.footprints)

    @property
    def empty(self) -> bool:
        return not self.symbols and not self.footprints

    def has_symbol(self, library_id: str) -> bool:
        """True when ``Lib:Name`` exists in an installed symbol library."""
        return library_id in self.symbols or library_id.lower() in self._symbols_lower

    def has_footprint(self, library_id: str) -> bool:
        """True when ``Lib:Name`` exists in an installed footprint library."""
        return library_id in self.footprints or library_id.lower() in self._footprints_lower

    def search_symbols(self, query: str, limit: int = 20) -> list[str]:
        return _search(self.symbols, query, limit)

    def search_footprints(self, query: str, limit: int = 20) -> list[str]:
        return _search(self.footprints, query, limit)

    def suggest_symbol(self, library_id: str, limit: int = 3) -> list[str]:
        return _suggest(self.symbols, library_id, limit)

    def suggest_footprint(self, library_id: str, limit: int = 3) -> list[str]:
        return _suggest(self.footprints, library_id, limit)

    def summary(self) -> str:
        symbols, footprints = self.counts()
        return (
            f"{symbols} symbols and {footprints} footprints "
            f"from {len(self.symbol_dirs)} directories"
        )


def _search(names: Iterable[str], query: str, limit: int) -> list[str]:
    needle = query.lower()
    hits = [name for name in names if needle in name.lower()]
    # Prefer short names: "R" before "R_PHOTO_10".
    hits.sort(key=lambda name: (len(name), name))
    return hits[:limit]


def _suggest(names: Iterable[str], library_id: str, limit: int) -> list[str]:
    """Real names close to a fabricated one, so the error can teach the correct answer.

    A model writing ``Device:OpAmp_Generic`` should be shown ``Amplifier_Operational:Opamp_Dual``,
    not a lecture. Prefixes are tried longest first, then the whole library goes through a fuzzy
    match, so something usable always comes back when the libraries are not empty.
    """
    catalogue = list(names)
    if not catalogue:
        return []
    library, _, tail = library_id.rpartition(":")
    parts = [part for part in re.split(r"[^0-9A-Za-z]+", tail) if part]
    for size in range(len(parts), 0, -1):
        prefix = "_".join(parts[:size]).lower()
        hits = [name for name in catalogue if prefix in name.lower()]
        if hits:
            return _search(hits, "", limit)
    in_library = [
        name for name in catalogue if library and name.lower().startswith(f"{library.lower()}:")
    ]
    pool = in_library or catalogue
    close = difflib.get_close_matches(
        tail.lower(), [name.split(":")[-1].lower() for name in pool], limit, cutoff=0.5
    )
    if close:
        return [
            next(name for name in pool if name.split(":")[-1].lower() == match) for match in close
        ]
    return _search(pool, "", limit)


def _fingerprint(dirs: Sequence[Path]) -> list[list[str | int]]:
    """A cheap signature per directory: path, entry count, newest mtime."""
    signature: list[list[str | int]] = []
    for directory in dirs:
        if not directory.is_dir():
            continue
        entries = 0
        newest = 0.0
        for entry in directory.iterdir():
            entries += 1
            try:
                newest = max(newest, entry.stat().st_mtime)
            except OSError:
                continue
        signature.append([str(directory), entries, int(newest)])
    return signature


def discover(refresh: bool = False, project: Path | None = None) -> LibraryIndex:
    """Build (or load) the index of installed libraries, plus a project's own.

    ``project`` adds the libraries a schematic declares in ``sym-lib-table``/``fp-lib-table`` and
    anything under its ``libs/`` folder. That is what makes an imported library visible to the
    gate without the caller exporting environment variables first.
    """
    base = _installed(refresh)
    return _with_project(base, project) if project is not None else base


def _installed(refresh: bool) -> LibraryIndex:
    """The machine-wide index, cached on disk."""
    symbols_roots = [path for path in symbol_dirs() if path.is_dir()]
    footprints_roots = [path for path in footprint_dirs() if path.is_dir()]
    signature = {
        "version": CACHE_VERSION,
        "symbols": _fingerprint(symbols_roots),
        "footprints": _fingerprint(footprints_roots),
    }
    cache = _cache_file()
    if not refresh and cache is not None:
        cached = _read_cache(cache, signature)
        if cached is not None:
            return cached

    symbols: set[str] = set()
    for root in symbols_roots:
        for library in sorted(root.glob("*.kicad_sym")):
            try:
                text = library.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise KicadError(f"{library}: {exc.strerror}") from exc
            prefix = library.stem
            symbols.update(f"{prefix}:{name}" for name in symbol_names(text))

    footprints: set[str] = set()
    for root in footprints_roots:
        for library in sorted(root.glob("*.pretty")):
            prefix = library.stem
            for model in library.glob("*.kicad_mod"):
                footprints.add(f"{prefix}:{model.stem}")

    index = LibraryIndex(
        symbols=frozenset(symbols),
        footprints=frozenset(footprints),
        symbol_dirs=tuple(symbols_roots),
        footprint_dirs=tuple(footprints_roots),
    )
    if cache is not None and not index.empty:
        _write_cache(cache, signature, index)
    return index


def project_libraries(project: Path) -> tuple[set[str], set[str]]:
    """Symbol and footprint ids a project declares, from its library tables and ``libs/``."""
    symbols: set[str] = set()
    footprints: set[str] = set()
    for table, kind in (("sym-lib-table", "symbol"), ("fp-lib-table", "footprint")):
        for name, uri in _read_table(project / table).items():
            path = _resolve_uri(uri, project)
            if path is None:
                continue
            if kind == "symbol" and path.suffix == ".kicad_sym" and path.is_file():
                symbols.update(f"{name}:{symbol}" for symbol in _symbols_in(path))
            elif kind == "footprint" and path.suffix == ".pretty" and path.is_dir():
                footprints.update(f"{name}:{model.stem}" for model in path.glob("*.kicad_mod"))
    conventional = project / "libs"
    if conventional.is_dir():
        for library in conventional.glob("*.kicad_sym"):
            symbols.update(f"{library.stem}:{symbol}" for symbol in _symbols_in(library))
        for library in conventional.glob("*.pretty"):
            footprints.update(
                f"{library.stem}:{model.stem}" for model in library.glob("*.kicad_mod")
            )
    return symbols, footprints


def _with_project(index: LibraryIndex, project: Path) -> LibraryIndex:
    symbols, footprints = project_libraries(project)
    if not symbols and not footprints:
        return index
    return LibraryIndex(
        symbols=index.symbols | symbols,
        footprints=index.footprints | footprints,
        symbol_dirs=index.symbol_dirs + (project,),
        footprint_dirs=index.footprint_dirs,
    )


def _symbols_in(path: Path) -> tuple[str, ...]:
    try:
        return symbol_names(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ()


def _resolve_uri(uri: str, project: Path) -> Path | None:
    """Expand the variables KiCad allows in a library table entry."""
    expanded = uri.replace("${KIPRJMOD}", str(project)).replace("$(KIPRJMOD)", str(project))
    expanded = expanded.replace("${KICAD10_SYMBOL_DIR}", str(project))
    candidate = Path(expanded)
    if not candidate.is_absolute():
        candidate = project / candidate
    return candidate if candidate.exists() else None


def _read_table(path: Path) -> dict[str, str]:
    """Read ``(lib (name …)(uri …))`` entries from a KiCad library table."""
    from eng_harness.kicad.sexpr import children, parse

    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    entries: dict[str, str] = {}
    try:
        forms = parse(text)
    except Exception:  # a broken table must not take the whole check down
        return {}
    for form in forms:
        for lib in children(form, "lib"):
            # A table row is (lib (name "X")(type "KiCad")(uri "path")...): read the children,
            # not the flattened arguments, or "name" itself looks like the library name.
            name = _first_of(lib, "name")
            uri = _first_of(lib, "uri")
            if name and uri.endswith((".kicad_sym", ".pretty")):
                entries[name] = uri
    return entries


def _first_of(node: object, key: str) -> str:
    from eng_harness.kicad.sexpr import args, child

    found = child(node, key)  # type: ignore[arg-type]
    values = args(found) if found is not None else []
    return values[0] if values else ""


def _cache_file() -> Path | None:
    override = os.environ.get(CACHE_ENV)
    return Path(override) if override else Path(CACHE_PATH)


def _read_cache(path: Path, signature: dict[str, object]) -> LibraryIndex | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if payload.get("signature") != signature:
        return None
    try:
        return LibraryIndex(
            symbols=frozenset(payload["symbols"]),
            footprints=frozenset(payload["footprints"]),
            symbol_dirs=tuple(Path(p) for p in payload["symbol_dirs"]),
            footprint_dirs=tuple(Path(p) for p in payload["footprint_dirs"]),
        )
    except (KeyError, TypeError):
        return None


def _write_cache(path: Path, signature: dict[str, object], index: LibraryIndex) -> None:
    payload = {
        "signature": signature,
        "created": time.time(),
        "symbols": sorted(index.symbols),
        "footprints": sorted(index.footprints),
        "symbol_dirs": [str(p) for p in index.symbol_dirs],
        "footprint_dirs": [str(p) for p in index.footprint_dirs],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        return  # a cache we cannot write is still a correct index


def iter_ids(names: Iterable[str]) -> Iterator[str]:
    """Yield ids sorted, for stable reporting."""
    yield from sorted(names)
