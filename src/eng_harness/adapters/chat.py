"""OpenAI-compatible Chat Completions, for hosted and self-hosted endpoints."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

from eng_harness.adapters.base import BaseLLMAdapter, LLMRequest, LLMResponse, ToolProposal
from eng_harness.config import FinishReason
from eng_harness.core.budget import Usage

_FINISH: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "content_filter": "refusal",
}


class ChatCompletionsAdapter(BaseLLMAdapter):
    supports_streaming = True
    supports_tools = True

    def _url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        role = self.config.system_role or "system"
        if role == "user":
            messages = [{"role": "user", "content": f"{request.system}\n\n{request.user}"}]
        else:
            messages = [
                {"role": role, "content": request.system},
                {"role": "user", "content": request.user},
            ]
        payload: dict[str, Any] = {
            "model": self.model,
            self.config.token_parameter or "max_tokens": request.max_output_tokens,
            "messages": messages,
        }
        if request.effort:
            payload["reasoning_effort"] = request.effort
        if request.tools:
            payload["tools"] = [
                {"type": "function", "function": asdict(tool)} for tool in request.tools
            ]
        return payload

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        choice = data["choices"][0]
        message = choice["message"]
        text = message.get("content") or ""
        if isinstance(text, list):
            text = "".join(part["text"] for part in text if part.get("type") == "text")
        if not isinstance(text, str):
            raise TypeError("expected chat content to be text")
        finish = _FINISH.get(choice.get("finish_reason") or "", "other")
        if message.get("refusal"):
            finish = "refusal"
        usage = data.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return LLMResponse(
            text=text,
            usage=Usage(
                usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0, cached
            ),
            finish_reason=finish,
            model=data.get("model") or self.model,
            tool_proposals=tuple(
                ToolProposal(call["id"], call["function"]["name"], call["function"]["arguments"])
                for call in message.get("tool_calls") or []
                if call.get("type", "function") == "function"
            ),
        )

    def _parse_stream(self, events: Iterator[dict[str, Any]]) -> LLMResponse:
        message: dict[str, Any] = {"content": ""}
        choice: dict[str, Any] = {"message": message}
        response: dict[str, Any] = {"choices": [choice]}
        calls: dict[int, dict[str, Any]] = {}
        for event in events:
            for key in ("model", "usage"):
                if event.get(key) is not None:
                    response[key] = event[key]
            for item in event.get("choices", []):
                if item.get("index", 0) != 0:
                    continue
                if item.get("finish_reason") is not None:
                    choice["finish_reason"] = item["finish_reason"]
                delta = item.get("delta") or {}
                message["content"] += delta.get("content") or ""
                if delta.get("refusal"):
                    message["refusal"] = True
                for update in delta.get("tool_calls") or []:
                    call = calls.setdefault(
                        update["index"],
                        {
                            "id": "",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    call["id"] += update.get("id") or ""
                    function = update.get("function") or {}
                    for key in ("name", "arguments"):
                        call["function"][key] += function.get(key) or ""
        if "finish_reason" in choice:
            message["tool_calls"] = [calls[index] for index in sorted(calls)]
        return self._parse(response)
