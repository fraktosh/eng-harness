"""Provider-neutral request/response types and the shared HTTP call."""

from __future__ import annotations

import json
import os
import time
from abc import ABC, abstractmethod
from collections.abc import Generator, Iterator
from contextlib import closing
from dataclasses import dataclass
from typing import Any, ClassVar
from urllib.parse import quote

import httpx

from eng_harness.config import FinishReason as FinishReason
from eng_harness.config import ProviderConfig
from eng_harness.core.budget import Usage
from eng_harness.errors import AdapterError, ConfigError

_RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}
_MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class LLMRequest:
    system: str
    user: str
    max_output_tokens: int
    #: Reasoning effort, passed through as-is; None keeps the provider's default.
    effort: str | None = None
    tools: tuple[LLMTool, ...] = ()


@dataclass(frozen=True)
class LLMTool:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolProposal:
    """Untrusted model output. Only the execution plane can authorize dispatch."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class LLMResponse:
    text: str
    usage: Usage
    finish_reason: FinishReason
    model: str
    tool_proposals: tuple[ToolProposal, ...] = ()


class BaseLLMAdapter(ABC):
    """Subclasses translate to and from one wire format; HTTP handling lives here."""

    default_base_url: ClassVar[str] = ""
    default_key_env: ClassVar[str | None] = None
    default_key_header: ClassVar[str] = "Authorization"
    requires_key: ClassVar[bool] = False
    supports_streaming: ClassVar[bool] = False
    supports_tools: ClassVar[bool] = False

    def __init__(self, config: ProviderConfig, client: httpx.Client | None = None) -> None:
        if not config.model or not config.model.strip():
            raise ConfigError("set a model in the provider profile or pass --model")
        self.config = config
        self.model = config.model
        self.base_url = (config.base_url or self.default_base_url).rstrip("/")
        endpoint = config.endpoint
        if endpoint:
            endpoint = endpoint.replace("{model}", quote(self.model, safe=""))
        else:
            endpoint = self._url()
        try:
            self._endpoint = httpx.URL(endpoint)
        except httpx.InvalidURL as exc:
            raise ConfigError("provider URL is invalid") from exc
        if self._endpoint.scheme not in {"http", "https"} or not self._endpoint.host:
            raise ConfigError("provider URL must be an absolute HTTP(S) URL")
        if self._endpoint.userinfo:
            raise ConfigError("use api_key_env for credentials instead of placing them in the URL")
        self._display_url = str(self._endpoint.copy_with(query=None, fragment=None))
        self._timeout = config.timeout_seconds or 600.0
        self._attempts = config.max_attempts or _MAX_ATTEMPTS
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(self._timeout, connect=min(10, self._timeout))
        )

    @abstractmethod
    def _url(self) -> str:
        ...

    def _headers(self, api_key: str | None) -> dict[str, str]:
        if not api_key:
            return {}
        name = self.config.api_key_header or self.default_key_header
        return {name: f"Bearer {api_key}" if name.lower() == "authorization" else api_key}

    @abstractmethod
    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        ...

    @abstractmethod
    def _parse(self, data: Any) -> LLMResponse:
        ...

    def complete(self, request: LLMRequest) -> LLMResponse:
        if request.tools and not self.supports_tools:
            raise ConfigError("this provider API does not accept tool declarations")
        headers = httpx.Headers(self._headers(self._api_key()))
        headers.update(self.config.extra_headers)
        payload = self._payload(request) | self.config.extra_body
        try:
            if self.config.stream or payload.get("stream") is True:
                if not self.supports_streaming:
                    raise ConfigError("this provider API does not support streaming")
                with closing(self._events(headers, payload | {"stream": True})) as events:
                    return self._parse_stream(events)
            return self._parse(self._post(headers, payload))
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise AdapterError(
                f"unexpected response shape from {self._display_url}: {exc!r}"
            ) from exc

    def _parse_stream(self, events: Iterator[dict[str, Any]]) -> LLMResponse:
        raise ConfigError("this provider API does not support streaming")

    def _events(
        self, headers: httpx.Headers, payload: dict[str, Any]
    ) -> Generator[dict[str, Any], None, None]:
        headers = headers.copy()
        headers["Accept"] = "text/event-stream"
        for attempt in range(1, self._attempts + 1):
            started = False
            try:
                with self._client.stream(
                    "POST", self._endpoint, headers=headers, json=payload
                ) as response:
                    if response.status_code in _RETRY_STATUS and attempt < self._attempts:
                        time.sleep(_retry_delay(response, attempt))
                        continue
                    if not response.is_success:
                        raise AdapterError(f"{self._display_url} returned {response.status_code}")
                    if "text/event-stream" not in response.headers.get("content-type", ""):
                        raise AdapterError("provider did not return an SSE stream")
                    started = True
                    yield from _sse_events(response)
                    return
            except httpx.ConnectError as exc:
                if started or attempt >= self._attempts:
                    raise AdapterError(f"cannot connect to {self._display_url}") from exc
                time.sleep(2 ** (attempt - 1))
            except httpx.HTTPError as exc:
                raise AdapterError(f"stream from {self._display_url} failed") from exc

    def _api_key(self) -> str | None:
        explicit = self.config.api_key_env
        name = explicit or (self.default_key_env if self.config.api is None else None)
        key = os.environ.get(name) if name else None
        if name and not key and (explicit or self.requires_key):
            raise ConfigError(f"set {name} to use this provider")
        return key or None

    def _post(self, headers: httpx.Headers, payload: dict[str, Any]) -> Any:
        """POST with retries for failures that happen before any tokens are generated."""
        for attempt in range(1, self._attempts + 1):
            last = attempt == self._attempts
            try:
                response = self._client.post(self._endpoint, headers=headers, json=payload)
            except httpx.ConnectError as exc:
                if last:
                    raise AdapterError(f"cannot connect to {self._display_url}: {exc}") from exc
                time.sleep(2 ** (attempt - 1))
                continue
            except httpx.HTTPError as exc:  # e.g. read timeout: a retry could bill twice
                raise AdapterError(f"request to {self._display_url} failed: {exc!r}") from exc
            if response.status_code in _RETRY_STATUS and not last:
                time.sleep(_retry_delay(response, attempt))
                continue
            if not response.is_success:
                raise AdapterError(
                    f"{self._display_url} returned {response.status_code}: {response.text[:500]}"
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise AdapterError(f"{self._display_url} returned invalid JSON") from exc
            if not isinstance(data, dict | list):
                raise AdapterError(f"{self._display_url} returned unexpected JSON")
            return data
        raise AssertionError("unreachable")


def _sse_events(response: httpx.Response) -> Iterator[dict[str, Any]]:
    pending = b""
    parts: list[bytes] = []
    received = 0
    for chunk in response.iter_bytes():
        received += len(chunk)
        if received > 8 * 1024 * 1024:
            raise AdapterError("provider SSE response exceeded the size limit")
        pending += chunk
        lines = pending.split(b"\n")
        pending = lines.pop()
        for line in lines:
            line = line.removesuffix(b"\r")
            if line.startswith(b"data:"):
                parts.append(line[5:].removeprefix(b" "))
            elif not line and parts:
                data = b"\n".join(parts)
                parts.clear()
                if data == b"[DONE]":
                    return
                try:
                    value = json.loads(data)
                except (ValueError, UnicodeDecodeError) as exc:
                    raise AdapterError("provider returned invalid SSE JSON") from exc
                if not isinstance(value, dict) or "error" in value:
                    raise AdapterError("provider returned an SSE error")
                yield value


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(max(float(response.headers["retry-after"]), 0), 60)
    except (KeyError, ValueError):
        return float(2 ** (attempt - 1))
