"""DigiKey access through ``digikey-api`` (peeter123), when that package is installed.

That package is the mature implementation: Apache-2.0, maintained, pydantic models generated from
DigiKey's own v4 OpenAPI documents, and all three OAuth2 flows. Where it is available this adapter
is preferred over the hand-rolled HTTP client, because a maintained model of a vendor API beats a
private copy of it.

The adapter is deliberately duck-typed: it reads attributes rather than importing each model by
name, so a field rename inside the library does not break the import here.
"""

from __future__ import annotations

import os
from typing import Any

from eng_harness.parts.digikey import Part, PartNotFound, PartsError, PriceBreak

#: Name reported by ``eng-harness parts sources``.
BACKEND = "digikey-api"
#: Their package, imported lazily so the dependency stays optional.
PACKAGE = "digikey"


def available() -> bool:
    """True when ``digikey-api`` can be imported."""
    try:
        import digikey  # noqa: F401
    except ImportError:
        return False
    return True


def version() -> str | None:
    """The installed adapter version, if any."""
    try:
        import digikey
    except ImportError:
        return None
    return getattr(digikey, "__version__", None)


def sandbox_from_env() -> bool:
    """Honour both spellings: their ``DIGIKEY_CLIENT_SANDBOX`` and our ``DIGIKEY_ENV=sandbox``."""
    flag = os.environ.get("DIGIKEY_CLIENT_SANDBOX", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    return os.environ.get("DIGIKEY_ENV", "").strip().lower() == "sandbox"


class LibraryClient:
    """The same surface as :class:`~eng_harness.parts.digikey.DigiKeyClient`, other backend."""

    def __init__(self, client: Any) -> None:
        self._client = client

    @classmethod
    def from_env(cls) -> LibraryClient:
        """Build from ``DIGIKEY_CLIENT_ID``/``DIGIKEY_CLIENT_SECRET``, the names both sides use."""
        if not available():
            raise PartsError(
                "the digikey-api backend is not installed\n"
                "  install it with: pip install 'eng-harness[digikey]'"
            )
        client_id = os.environ.get("DIGIKEY_CLIENT_ID", "").strip()
        client_secret = os.environ.get("DIGIKEY_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise PartsError(
                "DigiKey needs API credentials, and none are configured.\n"
                "  set DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET\n"
                "  create an app at https://developer.digikey.com to obtain them"
            )
        from digikey import DigikeyClient

        return cls(DigikeyClient(client_id, client_secret, sandbox=sandbox_from_env()))

    # -- queries ------------------------------------------------------------

    def search(self, query: str, limit: int = 10) -> list[Part]:
        text = query.strip()
        if not text:
            raise PartsError("the search query is empty")
        try:
            response = self._client.keyword_search(text, limit=max(1, limit))
        except Exception as exc:  # the library raises its own exception types
            raise _translate(exc, f"keyword search for {text!r}") from exc
        products = getattr(response, "products", None) or []
        return [part for record in products if (part := _map(record)) is not None]

    def product(self, number: str) -> Part:
        product_number = number.strip()
        if not product_number:
            raise PartsError("the product number is empty")
        try:
            details = self._client.product_details(product_number)
        except Exception as exc:
            raise _translate(exc, f"product {product_number}") from exc
        record = getattr(details, "product", details)
        part = _map(record)
        if part is None:
            raise PartNotFound(f"DigiKey has no record for {product_number}")
        return part


def _translate(exc: Exception, what: str) -> PartsError:
    """Their exception, our vocabulary: a missing part is not the same as an outage."""
    text = str(exc)
    status = getattr(exc, "status", None)
    if status == 404 or "not found" in text.lower() or "404" in text:
        return PartNotFound(f"DigiKey has no record for {what}")
    return PartsError(f"DigiKey request failed for {what}: {text}")


def _map(record: Any) -> Part | None:
    """Map one v4 ``Product`` onto our :class:`Part`, tolerating missing fields."""
    number = _text(getattr(record, "manufacturer_product_number", None))
    if not number:
        return None
    manufacturer = getattr(record, "manufacturer", None)
    description = getattr(record, "description", None)
    status = getattr(record, "product_status", None)
    stock = getattr(record, "quantity_available", None)
    return Part(
        number=number,
        manufacturer=_text(getattr(manufacturer, "name", None)) or "",
        description=_text(getattr(description, "product_description", None)) or "",
        status=_text(getattr(status, "status", None)) or "",
        datasheet=_text(getattr(record, "datasheet_url", None)),
        stock=int(stock) if isinstance(stock, int | float) else None,
        prices=_prices(record),
        source=BACKEND,
    )


def _prices(record: Any) -> tuple[PriceBreak, ...]:
    """Every break from every package variation, cheapest quantity first."""
    breaks: list[PriceBreak] = []
    for variation in getattr(record, "product_variations", None) or []:
        for price in getattr(variation, "standard_pricing", None) or []:
            quantity = getattr(price, "break_quantity", None)
            unit = getattr(price, "unit_price", None)
            if isinstance(quantity, int | float) and isinstance(unit, int | float):
                breaks.append(PriceBreak(int(quantity), float(unit)))
    breaks.sort(key=lambda break_: break_.quantity)
    return tuple(breaks)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
