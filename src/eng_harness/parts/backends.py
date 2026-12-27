"""Choose a DigiKey backend: the maintained ``digikey-api`` package, or the built-in client.

Preference order, so the better implementation wins where it is installed:

1. ``digikey-api`` (peeter123) — pydantic models from DigiKey's own v4 OpenAPI documents.
2. the built-in HTTP client — no extra dependency, same v4 endpoints.

``ENG_HARNESS_PARTS_BACKEND`` pins the choice: ``auto`` (default), ``library``, or ``http``.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

from eng_harness.errors import ConfigError
from eng_harness.parts import digikey_api
from eng_harness.parts.digikey import DigiKeyClient, Part

ENV = "ENG_HARNESS_PARTS_BACKEND"
CHOICES = ("auto", "library", "http")


class Backend(Protocol):
    """What a parts backend must offer."""

    def search(self, query: str, limit: int = 10) -> list[Part]: ...

    def product(self, number: str) -> Part: ...


def preferred() -> str:
    """The backend a call would use, without building one."""
    choice = os.environ.get(ENV, "auto").strip().lower() or "auto"
    if choice not in CHOICES:
        raise ConfigError(f"{ENV}='{choice}' is not one of: {', '.join(CHOICES)}")
    if choice == "auto":
        return "library" if digikey_api.available() else "http"
    if choice == "library" and not digikey_api.available():
        raise ConfigError(
            "the library backend was requested but digikey-api is not installed\n"
            "  install it with: pip install 'eng-harness[digikey]'"
        )
    return choice


def open_client() -> Backend:
    """Build the preferred backend, with credentials taken from the environment."""
    backend = preferred()
    if backend == "library":
        return digikey_api.LibraryClient.from_env()
    return DigiKeyClient.from_env()


def describe() -> dict[str, Any]:
    """What the backend situation is, for a report."""
    return {
        "preferred": preferred(),
        "library_installed": digikey_api.available(),
        "library_version": digikey_api.version(),
        "override": os.environ.get(ENV),
    }
