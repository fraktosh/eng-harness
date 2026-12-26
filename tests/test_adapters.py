from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from eng_harness.adapters import ADAPTERS, LLMRequest, LLMResponse
from eng_harness.config import ProviderConfig
from eng_harness.core.budget import Usage
from eng_harness.errors import AdapterError, ConfigError

REQUEST = LLMRequest("SYS", "USER", 100, "low")

ANTHROPIC = {
    "model": "m",
    "stop_reason": "end_turn",
    "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "ok"}],
    "usage": {"input_tokens": 5, "cache_read_input_tokens": 3, "output_tokens": 2},
}
OPENAI = {
    "model": "m",
    "status": "completed",
    "incomplete_details": None,
    "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "content": [{"type": "output_text", "text": "ok"}]},
    ],
    "usage": {
        "input_tokens": 8,
        "input_tokens_details": {"cached_tokens": 3},
        "output_tokens": 2,
    },
}
GEMINI = {
    "modelVersion": "m",
    "candidates": [
        {
            "finishReason": "STOP",
            "content": {"parts": [{"text": "hidden", "thought": True}, {"text": "ok"}]},
        }
    ],
    "usageMetadata": {
        "promptTokenCount": 8,
        "cachedContentTokenCount": 3,
        "candidatesTokenCount": 1,
        "thoughtsTokenCount": 1,
    },
}
LOCAL = {
    "model": "m",
    "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
    "usage": {
        "prompt_tokens": 8,
        "completion_tokens": 2,
        "prompt_tokens_details": {"cached_tokens": 3},
    },
}
REPLIES = {"anthropic": ANTHROPIC, "openai": OPENAI, "gemini": GEMINI, "local": LOCAL}


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "LOCAL_LLM_API_KEY"):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setattr("time.sleep", lambda _: None)


def call(
    provider: str, *replies: httpx.Response | Exception, **config: Any
) -> tuple[LLMResponse, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply = replies[len(seen) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = httpx.Client(transport=httpx.MockTransport(handle))
    adapter = ADAPTERS[provider](ProviderConfig(model="m", **config), client)  # type: ignore[index]
    return adapter.complete(REQUEST), seen


@pytest.mark.parametrize("provider", REPLIES)
def test_response_is_normalized(provider: str) -> None:
    response, _ = call(provider, httpx.Response(200, json=REPLIES[provider]))
    assert response == LLMResponse("ok", Usage(8, 2, 3), "stop", "m")


@pytest.mark.parametrize(
    ("provider", "path", "header", "body"),
    [
        (
            "anthropic",
            "/v1/messages",
            ("x-api-key", "secret"),
            {
                "model": "m",
                "max_tokens": 100,
                "system": "SYS",
                "messages": [{"role": "user", "content": "USER"}],
                "output_config": {"effort": "low"},
            },
        ),
        (
            "openai",
            "/v1/responses",
            ("authorization", "Bearer secret"),
            {
                "model": "m",
                "max_output_tokens": 100,
                "instructions": "SYS",
                "input": "USER",
                "store": False,
                "reasoning": {"effort": "low"},
            },
        ),
        (
            "gemini",
            "/v1beta/models/m:generateContent",
            ("x-goog-api-key", "secret"),
            {
                "systemInstruction": {"parts": [{"text": "SYS"}]},
                "contents": [{"role": "user", "parts": [{"text": "USER"}]}],
                "generationConfig": {
                    "maxOutputTokens": 100,
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
        ),
        (
            "local",
            "/v1/chat/completions",
            ("authorization", "Bearer secret"),
            {
                "model": "m",
                "max_tokens": 100,
                "messages": [
                    {"role": "system", "content": "SYS"},
                    {"role": "user", "content": "USER"},
                ],
                "reasoning_effort": "low",
            },
        ),
    ],
)
def test_wire_format(
    provider: str, path: str, header: tuple[str, str], body: dict[str, Any]
) -> None:
    _, (request,) = call(provider, httpx.Response(200, json=REPLIES[provider]))
    assert request.url.path == path
    assert request.headers[header[0]] == header[1]
    assert json.loads(request.content) == body


@pytest.mark.parametrize(
    ("provider", "change", "expected"),
    [
        ("anthropic", {"stop_reason": "max_tokens"}, "length"),
        ("anthropic", {"stop_reason": "refusal", "content": []}, "refusal"),
        (
            "openai",
            {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
            "length",
        ),
        ("gemini", {"candidates": []}, "refusal"),
        ("gemini", {"candidates": [{"finishReason": "MAX_TOKENS"}]}, "length"),
        ("local", {"choices": [{"finish_reason": "length", "message": {}}]}, "length"),
    ],
)
def test_unfinished_answers(provider: str, change: dict[str, Any], expected: str) -> None:
    response, _ = call(provider, httpx.Response(200, json=REPLIES[provider] | change))
    assert response.finish_reason == expected


def test_retries_overload_then_succeeds() -> None:
    busy = httpx.Response(429, headers={"retry-after": "1"})
    _, seen = call("local", busy, httpx.ConnectError("x"), httpx.Response(200, json=LOCAL))
    assert len(seen) == 3


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(400, text="bad model"),
        httpx.Response(200, json={}),
        httpx.Response(200, text="<html>"),
        httpx.ReadTimeout("slow"),
    ],
)
def test_failures_are_not_retried(reply: httpx.Response | Exception) -> None:
    with pytest.raises(AdapterError):
        call("openai", reply)


def test_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        call("openai")
    monkeypatch.delenv("LOCAL_LLM_API_KEY")
    _, (request,) = call("local", httpx.Response(200, json=LOCAL))
    assert "authorization" not in request.headers


def test_extra_body_and_headers_are_merged() -> None:
    reply = httpx.Response(200, json=ANTHROPIC)
    _, (request,) = call("anthropic", reply, extra_body={"x": 1}, extra_headers={"h": "v"})
    assert json.loads(request.content)["x"] == 1
    assert request.headers["h"] == "v"
