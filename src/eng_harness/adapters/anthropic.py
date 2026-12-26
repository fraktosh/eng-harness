"""Anthropic Messages API."""

from __future__ import annotations

from typing import Any

from eng_harness.adapters.base import BaseLLMAdapter, FinishReason, LLMRequest, LLMResponse
from eng_harness.core.budget import Usage

_FINISH: dict[str, FinishReason] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "refusal": "refusal",
}


class AnthropicAdapter(BaseLLMAdapter):
    default_base_url = "https://api.anthropic.com/v1"
    default_key_env = "ANTHROPIC_API_KEY"
    default_key_header = "x-api-key"
    requires_key = True

    def _url(self) -> str:
        return f"{self.base_url}/messages"

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return super()._headers(api_key) | {"anthropic-version": "2026-10-21"}

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_output_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.user}],
        }
        if request.effort:
            payload["output_config"] = {"effort": request.effort}
        return payload

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        usage = data["usage"]
        cached = usage.get("cache_read_input_tokens") or 0
        written = usage.get("cache_creation_input_tokens") or 0
        return LLMResponse(
            text="".join(b["text"] for b in data["content"] if b["type"] == "text"),
            # input_tokens excludes cached tokens on this API
            usage=Usage(usage["input_tokens"] + cached + written, usage["output_tokens"], cached),
            finish_reason=_FINISH.get(data["stop_reason"], "other"),
            model=data["model"],
        )
