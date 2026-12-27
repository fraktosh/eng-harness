"""Where a *valid* KiCad library file can come from, and what that source actually offers.

The point of this table is honesty. A model asked for a part will happily invent a symbol; a
human asked "can we just fetch it?" deserves to know which vendors expose an API, which need a
signed-in browser download, and which are simply the libraries already on the machine. Nothing
here scrapes a website, and nothing here pretends a download succeeded.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Access(Enum):
    """How a provider lets a tool obtain a part."""

    #: Already on the machine; the harness indexes it directly.
    LOCAL = "local"
    #: A documented public API with credentials.
    API = "api"
    #: A signed-in browser download; the file is imported after the fact.
    DOWNLOAD = "download"
    #: Commercial/partner access, typically negotiated.
    PARTNER = "partner"


@dataclass(frozen=True)
class Source:
    """One place a symbol or footprint can come from."""

    key: str
    name: str
    access: Access
    #: What it can supply: symbols, footprints, 3D models, or just catalog data.
    supplies: tuple[str, ...]
    #: What a user has to do to get a file, in one line.
    how: str
    #: Why it is classified this way, so the claim can be checked later.
    note: str = ""

    @property
    def usable_by_a_tool(self) -> bool:
        """True only when a program can fetch the file without a human in a browser."""
        return self.access is Access.API


#: Every source this build knows about, with its real access route.
SOURCES: tuple[Source, ...] = (
    Source(
        key="kicad",
        name="KiCad official libraries",
        access=Access.LOCAL,
        supplies=("symbols", "footprints", "3d-models"),
        how="already installed with KiCad; `eng-harness kicad check` verifies against them",
        note="indexed from the local install, so it is the authority for every other check",
    ),
    Source(
        key="digikey",
        name="DigiKey Product Search API",
        access=Access.API,
        supplies=("catalog", "pricing", "datasheet-links"),
        how="`eng-harness parts search` needs DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET",
        note="catalog and datasheet metadata, not a KiCad library; DigiKey links out for CAD",
    ),
    Source(
        key="snapeda",
        name="SnapEDA",
        access=Access.DOWNLOAD,
        supplies=("symbols", "footprints", "3d-models"),
        how=(
            "download the .kicad_sym/.kicad_mod from the part page, then `eng-harness kicad import`"
        ),
        note=(
            "no public API is documented for programmatic part downloads; "
            "a login web flow is required"
        ),
    ),
    Source(
        key="ultralibrarian",
        name="Ultra Librarian",
        access=Access.PARTNER,
        supplies=("symbols", "footprints", "3d-models"),
        how="export a KiCad bundle through an account or partner integration, then import it",
        note="API access is a commercial arrangement rather than a public endpoint",
    ),
    Source(
        key="samacsys",
        name="SamacSys / Component Search Engine",
        access=Access.PARTNER,
        supplies=("symbols", "footprints", "3d-models"),
        how="download the KiCad model, then `eng-harness kicad import`",
        note=(
            "an account-scoped API exists for integration partners; "
            "consumer access is a web download"
        ),
    ),
)


def by_key(key: str) -> Source | None:
    """Look a source up by its short key."""
    return next((source for source in SOURCES if source.key == key), None)


def fetchable() -> tuple[Source, ...]:
    """Sources a tool may query on its own, with credentials."""
    return tuple(source for source in SOURCES if source.usable_by_a_tool)
