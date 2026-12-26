"""Local OpenAI-compatible servers (Ollama, vLLM, llama.cpp) via Chat Completions."""

from __future__ import annotations

from typing import Any

from eng_harness.adapters.base import BaseLLMAdapter, FinishReason, LLMRequest, LLMResponse
from eng_harness.core.budget import Usage

_FINISH: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "content_filter": "refusal",
}


class LocalAdapter(BaseLLMAdapter):
    default_base_url = "http://localhost:11434/v1"
    default_key_env = "LOCAL_LLM_API_KEY"
    requires_key = False

    def _url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_output_tokens,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        if request.effort:
            payload["reasoning_effort"] = request.effort
        return payload

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        choice = data["choices"][0]
        usage = data.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return LLMResponse(
            text=choice["message"].get("content") or "",
            usage=Usage(
                usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0, cached
            ),
            finish_reason=_FINISH.get(choice.get("finish_reason") or "", "other"),
            model=data.get("model", self.model),
        )
