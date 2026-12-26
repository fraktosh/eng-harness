"""Provider-neutral request/response types and the shared HTTP call."""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import httpx

from eng_harness.config import ProviderConfig
from eng_harness.core.budget import Usage
from eng_harness.errors import AdapterError, ConfigError

FinishReason = Literal["stop", "length", "refusal", "other"]
_RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}
_MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class LLMRequest:
    system: str
    user: str
    max_output_tokens: int
    #: Reasoning effort, passed through as-is; None keeps the provider's default.
    effort: str | None = None


@dataclass(frozen=True)
class LLMResponse:
    text: str
    usage: Usage
    finish_reason: FinishReason
    model: str


class BaseLLMAdapter(ABC):
    """Subclasses translate to and from one wire format; HTTP handling lives here."""

    default_base_url: ClassVar[str]
    default_key_env: ClassVar[str]
    requires_key: ClassVar[bool] = True

    def __init__(self, config: ProviderConfig, client: httpx.Client | None = None) -> None:
        self.config = config
        self.model = config.model
        self.base_url = (config.base_url or self.default_base_url).rstrip("/")
        self._client = client or httpx.Client(timeout=httpx.Timeout(600, connect=10))

    @abstractmethod
    def _url(self) -> str: ...

    @abstractmethod
    def _headers(self, api_key: str | None) -> dict[str, str]: ...

    @abstractmethod
    def _payload(self, request: LLMRequest) -> dict[str, Any]: ...

    @abstractmethod
    def _parse(self, data: dict[str, Any]) -> LLMResponse: ...

    def complete(self, request: LLMRequest) -> LLMResponse:
        headers = self._headers(self._api_key()) | self.config.extra_headers
        data = self._post(headers, self._payload(request) | self.config.extra_body)
        try:
            return self._parse(data)
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise AdapterError(f"unexpected response shape from {self._url()}: {exc!r}") from exc

    def _api_key(self) -> str | None:
        name = self.config.api_key_env or self.default_key_env
        key = os.environ.get(name)
        if not key and self.requires_key:
            raise ConfigError(f"set {name} to use this provider")
        return key or None

    def _post(self, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        """POST with retries for failures that happen before any tokens are generated."""
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            last = attempt == _MAX_ATTEMPTS
            try:
                response = self._client.post(self._url(), headers=headers, json=payload)
            except httpx.ConnectError as exc:
                if last:
                    raise AdapterError(f"cannot connect to {self.base_url}: {exc}") from exc
                time.sleep(2 ** (attempt - 1))
                continue
            except httpx.HTTPError as exc:  # e.g. read timeout: a retry could bill twice
                raise AdapterError(f"request to {self.base_url} failed: {exc!r}") from exc
            if response.status_code in _RETRY_STATUS and not last:
                time.sleep(_retry_delay(response, attempt))
                continue
            if response.is_error:
                raise AdapterError(
                    f"{self.base_url} returned {response.status_code}: {response.text[:500]}"
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise AdapterError(f"{self.base_url} returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise AdapterError(f"{self.base_url} returned unexpected JSON")
            return data
        raise AssertionError("unreachable")


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(max(float(response.headers["retry-after"]), 0), 60)
    except (KeyError, ValueError):
        return float(2 ** (attempt - 1))
