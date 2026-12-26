"""Map a configurable JSON request and response to the harness's text interface."""

from __future__ import annotations

from typing import Any

import httpx

from eng_harness.adapters.base import BaseLLMAdapter, LLMRequest, LLMResponse
from eng_harness.config import FinishReason, ProviderConfig
from eng_harness.core.budget import Usage
from eng_harness.errors import ConfigError

_FINISH: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "refusal": "refusal",
}


def _render(template: Any, values: dict[str, Any]) -> Any:
    if isinstance(template, dict):
        return {key: _render(value, values) for key, value in template.items()}
    if isinstance(template, list):
        return [_render(value, values) for value in template]
    if isinstance(template, str):
        return values.get(template, template)
    return template


def _lookup(data: Any, pointer: str | None) -> Any:
    if pointer is None:
        return None
    if pointer == "":
        return data
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict):
            data = data.get(key)
        elif isinstance(data, list) and key.isascii() and key.isdecimal():
            index = int(key)
            data = data[index] if index < len(data) else None
        else:
            return None
    return data


def _tokens(data: Any, pointer: str | None) -> int:
    value = _lookup(data, pointer)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TypeError(f"expected a nonnegative token count at {pointer!r}")
    return int(value)


class JSONAdapter(BaseLLMAdapter):
    def __init__(self, config: ProviderConfig, client: httpx.Client | None = None) -> None:
        if config.json_api is None:
            raise ConfigError("api: json requires a json_api request and response mapping")
        self._mapping = config.json_api
        super().__init__(config, client)

    def _url(self) -> str:
        return self.base_url

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        values = {
            "{system}": request.system,
            "{user}": request.user,
            "{prompt}": f"{request.system}\n\n{request.user}",
            "{model}": self.model,
            "{max_output_tokens}": request.max_output_tokens,
            "{effort}": request.effort,
        }
        return {key: _render(value, values) for key, value in self._mapping.request.items()}

    def _parse(self, data: Any) -> LLMResponse:
        fields = self._mapping.response
        finish: FinishReason = "stop"
        if fields.finish_reason is not None:
            reason = str(_lookup(data, fields.finish_reason))
            finish = fields.finish_map.get(reason, _FINISH.get(reason, "other"))
        text = _lookup(data, fields.text)
        if isinstance(text, list) and all(isinstance(part, str) for part in text):
            text = "".join(text)
        if text is None and finish in ("refusal", "length"):
            text = ""
        if not isinstance(text, str):
            raise TypeError(f"expected text at {fields.text!r}")
        model = _lookup(data, fields.model)
        if model is not None and not isinstance(model, str):
            raise TypeError(f"expected a model name at {fields.model!r}")
        return LLMResponse(
            text=text,
            usage=Usage(
                _tokens(data, fields.input_tokens),
                _tokens(data, fields.output_tokens),
                _tokens(data, fields.cached_tokens),
            ),
            finish_reason=finish,
            model=model or self.model,
        )
