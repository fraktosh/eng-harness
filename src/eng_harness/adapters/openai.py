"""OpenAI Responses API."""

from __future__ import annotations

from typing import Any

from eng_harness.adapters.base import BaseLLMAdapter, FinishReason, LLMRequest, LLMResponse
from eng_harness.core.budget import Usage


class OpenAIAdapter(BaseLLMAdapter):
    default_base_url = "https://api.openai.com/v1"
    default_key_env = "OPENAI_API_KEY"

    def _url(self) -> str:
        return f"{self.base_url}/responses"

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"}

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "instructions": request.system,
            "input": request.user,
            "max_output_tokens": request.max_output_tokens,
            "store": False,  # single-turn: no need to keep the prompt server-side
        }
        if request.effort:
            payload["reasoning"] = {"effort": request.effort}
        return payload

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        parts = [
            part for item in data["output"] if item["type"] == "message" for part in item["content"]
        ]
        reason = (data.get("incomplete_details") or {}).get("reason")
        finish: FinishReason
        if reason == "content_filter" or any(p["type"] == "refusal" for p in parts):
            finish = "refusal"
        elif reason == "max_output_tokens":
            finish = "length"
        else:
            finish = "stop" if data["status"] == "completed" else "other"
        usage = data["usage"]
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
        return LLMResponse(
            text="".join(p["text"] for p in parts if p["type"] == "output_text"),
            usage=Usage(usage["input_tokens"], usage["output_tokens"], cached),
            finish_reason=finish,
            model=data["model"],
        )
