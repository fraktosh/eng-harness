"""Google Gemini ``generateContent`` API."""

from __future__ import annotations

from typing import Any

from eng_harness.adapters.base import BaseLLMAdapter, FinishReason, LLMRequest, LLMResponse
from eng_harness.core.budget import Usage

_FINISH: dict[str, FinishReason] = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "refusal",
    "RECITATION": "refusal",
    "BLOCKLIST": "refusal",
    "PROHIBITED_CONTENT": "refusal",
    "SPII": "refusal",
}


class GeminiAdapter(BaseLLMAdapter):
    default_base_url = "https://generativelanguage.googleapis.com/v1beta"
    default_key_env = "GEMINI_API_KEY"

    def _url(self) -> str:
        return f"{self.base_url}/models/{self.model}:generateContent"

    def _headers(self, api_key: str | None) -> dict[str, str]:
        return {"x-goog-api-key": api_key or ""}

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        generation: dict[str, Any] = {"maxOutputTokens": request.max_output_tokens}
        if request.effort:
            generation["thinkingConfig"] = {"thinkingLevel": request.effort}
        return {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [{"role": "user", "parts": [{"text": request.user}]}],
            "generationConfig": generation,
        }

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        meta = data.get("usageMetadata") or {}
        usage = Usage(
            meta.get("promptTokenCount") or 0,
            # thinking tokens are billed as output but reported separately
            (meta.get("candidatesTokenCount") or 0) + (meta.get("thoughtsTokenCount") or 0),
            meta.get("cachedContentTokenCount") or 0,
        )
        model = data.get("modelVersion", self.model)
        if not data.get("candidates"):  # the prompt itself was blocked
            return LLMResponse("", usage, "refusal", model)
        candidate = data["candidates"][0]
        parts = (candidate.get("content") or {}).get("parts") or []
        return LLMResponse(
            text="".join(p.get("text", "") for p in parts if not p.get("thought")),
            usage=usage,
            finish_reason=_FINISH.get(candidate.get("finishReason", ""), "other"),
            model=model,
        )
