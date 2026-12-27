"""DigiKey Product Search API v4: the authoritative catalog to check a part against.

There is no official DigiKey MCP server. The reliable implementation is DigiKey's own REST API,
so this module wraps it directly instead of adding a second-hand dependency: OAuth2 client
credentials, bounded requests, and no secret ever written to disk or to a log.

Credentials come from the environment (``DIGIKEY_CLIENT_ID``, ``DIGIKEY_CLIENT_SECRET``), which
is how the host agent supplies them. Nothing here invents a part number, a price or a stock
figure: when the API is unavailable the answer is an error, not a plausible guess.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from eng_harness.errors import ConfigError, HarnessError

#: API hosts. The sandbox serves the same shapes with test data.
HOSTS = {
    "production": "https://api.digikey.com",
    "sandbox": "https://sandbox-api.digikey.com",
}
TOKEN_PATH = "/v1/oauth2/token"
SEARCH_PATH = "/products/v4/search/keyword"
DETAIL_PATH = "/products/v4/search/{product}/productdetails"
#: Seconds before a request is abandoned.
TIMEOUT = 20.0
#: Default result count, and the most one call will ask for.
DEFAULT_LIMIT = 10
MAX_LIMIT = 50
#: Locale headers the API requires on every product call.
LOCALE_HEADERS = {
    "X-DIGIKEY-Locale-Site": "US",
    "X-DIGIKEY-Locale-Language": "en",
    "X-DIGIKEY-Locale-Currency": "USD",
}


class PartsError(HarnessError):
    """A parts lookup failed: no credentials, a rejected request, or an unexpected shape."""


class PartNotFound(PartsError):
    """The catalog has no such part.

    Separate from a failed request on purpose: a missing part number is a fact about the design,
    while an unreachable API is a fact about the network, and a check must not confuse them.
    """


@dataclass(frozen=True)
class PriceBreak:
    """One quantity/price pair from the catalog."""

    quantity: int
    unit_price: float
    currency: str = "USD"


@dataclass(frozen=True)
class Part:
    """What the catalog says about one orderable part number."""

    number: str
    manufacturer: str = ""
    description: str = ""
    status: str = ""
    datasheet: str | None = None
    stock: int | None = None
    prices: tuple[PriceBreak, ...] = field(default_factory=tuple)
    #: Where the record came from, so a report can cite it.
    source: str = "digikey"

    def price_at(self, quantity: int) -> PriceBreak | None:
        """The cheapest break that covers ``quantity``."""
        eligible = [break_ for break_ in self.prices if break_.quantity <= quantity]
        return max(eligible, key=lambda break_: break_.quantity) if eligible else None


@dataclass(frozen=True)
class Credentials:
    """DigiKey OAuth2 client credentials, read from the environment only."""

    client_id: str
    client_secret: str
    environment: str = "production"

    @classmethod
    def from_env(cls) -> Credentials:
        client_id = os.environ.get("DIGIKEY_CLIENT_ID", "").strip()
        client_secret = os.environ.get("DIGIKEY_CLIENT_SECRET", "").strip()
        environment = os.environ.get("DIGIKEY_ENV", "production").strip().lower() or "production"
        if environment not in HOSTS:
            raise ConfigError(
                f"DIGIKEY_ENV='{environment}' is not a known host (use production or sandbox)"
            )
        if not client_id or not client_secret:
            raise PartsError(
                "DigiKey needs API credentials, and none are configured.\n"
                "  the host agent supplies them as DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET\n"
                "  create an app at https://developer.digikey.com to obtain them\n"
                "  this tool never stores them and never writes them to config.yaml"
            )
        return cls(client_id, client_secret, environment)

    @property
    def host(self) -> str:
        return HOSTS[self.environment]

    def __str__(self) -> str:  # pragma: no cover - keeps a stray print harmless
        return f"DigiKeyCredentials({self.environment}, client_id={self.client_id[:4]}…)"


class DigiKeyClient:
    """A typed, bounded client for the parts catalog."""

    def __init__(
        self,
        credentials: Credentials,
        *,
        client: httpx.Client | None = None,
        timeout: float = TIMEOUT,
    ) -> None:
        self._credentials = credentials
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=False)
        self._token: str | None = None
        self._token_expires = 0.0

    @classmethod
    def from_env(cls) -> DigiKeyClient:
        return cls(Credentials.from_env())

    # -- auth ---------------------------------------------------------------

    def token(self) -> str:
        """A cached bearer token, fetched once until it nears expiry."""
        if self._token and time.monotonic() < self._token_expires:
            return self._token
        response = self._client.post(
            f"{self._credentials.host}{TOKEN_PATH}",
            data={
                "grant_type": "client_credentials",
                "client_id": self._credentials.client_id,
                "client_secret": self._credentials.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if response.status_code != 200:
            raise PartsError(
                "DigiKey rejected the credentials "
                f"(HTTP {response.status_code}); check DIGIKEY_CLIENT_ID/SECRET and DIGIKEY_ENV"
            )
        payload = _json(response, "token")
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise PartsError("DigiKey returned no access token")
        # Renew a minute early rather than mid-request.
        lifetime = payload.get("expires_in")
        seconds = float(lifetime) if isinstance(lifetime, int | float) else 600.0
        self._token = token
        self._token_expires = time.monotonic() + max(seconds - 60.0, 30.0)
        return token

    # -- queries ------------------------------------------------------------

    def search(self, query: str, limit: int = DEFAULT_LIMIT) -> list[Part]:
        """Keyword search over the catalog."""
        text = query.strip()
        if not text:
            raise ConfigError("the search query is empty")
        wanted = max(1, min(limit, MAX_LIMIT))
        payload = self._post(
            SEARCH_PATH,
            {
                "Keywords": text,
                "RecordCount": wanted,
                "RecordStartPosition": 0,
                "Limit": wanted,
            },
            "keyword search",
        )
        products = payload.get("Products")
        if not isinstance(products, list):
            raise PartsError("DigiKey returned no products list")
        return [part for entry in products if (part := _part(entry)) is not None]

    def product(self, number: str) -> Part:
        """Details for one orderable part number."""
        product = number.strip()
        if not product:
            raise ConfigError("the product number is empty")
        path = DETAIL_PATH.format(product=quote(product, safe=""))
        payload = self._post(path, {}, f"product {product}")
        part = _part(payload.get("Product", payload))
        if part is None:
            raise PartsError(f"DigiKey returned no record for {product}")
        return part

    def substitutes(self, number: str) -> Sequence[Part]:
        """Substitutes DigiKey lists for a part, when it lists any."""
        payload = self._post(
            DETAIL_PATH.format(product=quote(number.strip(), safe="")) + "/substitutions",
            {},
            f"substitutes for {number}",
        )
        entries = payload.get("Substitutes") or payload.get("Products") or []
        if not isinstance(entries, list):
            return ()
        return [part for entry in entries if (part := _part(entry)) is not None]

    # -- transport ----------------------------------------------------------

    def _post(self, path: str, body: dict[str, Any], what: str) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.token()}",
            "X-DIGIKEY-Client-Id": self._credentials.client_id,
            "Content-Type": "application/json",
            "Accept": "application/json",
        } | LOCALE_HEADERS
        response = self._client.post(f"{self._credentials.host}{path}", json=body, headers=headers)
        if response.status_code == 429:
            raise PartsError("DigiKey rate limit reached; wait before asking again")
        if response.status_code == 404:
            raise PartNotFound(f"DigiKey has no record for {what}")
        if response.status_code != 200:
            raise PartsError(f"DigiKey returned HTTP {response.status_code} for {what}")
        return _json(response, what)


def _json(response: httpx.Response, what: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise PartsError(f"DigiKey returned invalid JSON for {what}") from exc
    if not isinstance(payload, dict):
        raise PartsError(f"DigiKey returned an unexpected shape for {what}")
    return payload


def _part(entry: object) -> Part | None:
    """Map one catalog record, tolerating the fields the API omits."""
    if not isinstance(entry, dict):
        return None
    number = _text(entry.get("ManufacturerProductNumber")) or _text(entry.get("DigiKeyPartNumber"))
    if not number:
        return None
    manufacturer = entry.get("Manufacturer")
    name = _text(manufacturer.get("Name")) if isinstance(manufacturer, dict) else None
    description = entry.get("Description")
    text = _text(description.get("ProductDescription")) if isinstance(description, dict) else None
    prices: list[PriceBreak] = []
    for item in entry.get("StandardPricing") or []:
        if not isinstance(item, dict):
            continue
        quantity = item.get("BreakQuantity")
        price = item.get("UnitPrice")
        if isinstance(quantity, int | float) and isinstance(price, int | float):
            prices.append(PriceBreak(int(quantity), float(price)))
    prices.sort(key=lambda break_: break_.quantity)
    stock = entry.get("QuantityAvailable")
    return Part(
        number=number,
        manufacturer=name or "",
        description=text or "",
        status=_text(entry.get("ProductStatus")) or "",
        datasheet=_text(entry.get("DatasheetUrl")),
        stock=int(stock) if isinstance(stock, int | float) else None,
        prices=tuple(prices),
    )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
