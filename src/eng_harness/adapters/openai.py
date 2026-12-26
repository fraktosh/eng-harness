"""OpenAI Responses API."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

from eng_harness.adapters.base import (
    BaseLLMAdapter,
    FinishReason,
    LLMRequest,
    LLMResponse,
    ToolProposal,
)
from eng_harness.core.budget import Usage
from eng_harness.errors import AdapterError


class OpenAIAdapter(BaseLLMAdapter):
    default_base_url = "https://api.openai.com/v1"
    default_key_env = "OPENAI_API_KEY"
    requires_key = True
    supports_streaming = True
    supports_tools = True

    def _url(self) -> str:
        return f"{self.base_url}/responses"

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
        if request.tools:
            payload["tools"] = [{"type": "function", **asdict(tool)} for tool in request.tools]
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
            tool_proposals=tuple(
                ToolProposal(item["call_id"], item["name"], item["arguments"])
                for item in data["output"]
                if item["type"] == "function_call"
            ),
        )

    def _parse_stream(self, events: Iterator[dict[str, Any]]) -> LLMResponse:
        terminal = None
        for event in events:
            if event.get("type") in {"response.completed", "response.incomplete"}:
                terminal = event["response"]
            elif event.get("type") in {"response.failed", "error"}:
                raise AdapterError("provider Responses stream failed")
        if terminal is None:
            raise AdapterError("provider Responses stream ended before a terminal response")
        return self._parse(terminal)
