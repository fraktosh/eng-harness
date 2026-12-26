from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from eng_harness.adapters import LLMRequest, LLMTool, ToolProposal, create_adapter
from eng_harness.cli.main import app
from eng_harness.config import Config, ProviderConfig
from eng_harness.errors import ConfigError

REQUEST = LLMRequest("SYS", "USER", 128)


def test_named_preset_custom_auth_and_modern_token_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEY", "fake-secret")
    conf = Config.model_validate(
        {
            "providers": {
                "azure-dev": {
                    "endpoint": "https://cloud.invalid/deployments/{model}/chat/completions?api-version=preview",
                    "api_key_env": "KEY",
                    "api_key_header": "api-key",
                    "model": "test/name",
                    "system_role": "developer",
                    "token_parameter": "max_completion_tokens",
                }
            }
        }
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert "test%2Fname" in str(request.url)
        assert request.url.params["api-version"] == "preview"
        assert request.headers["api-key"] == "fake-secret"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["max_completion_tokens"] == 128 and body["messages"][0]["role"] == "developer"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "ok"}, "finish_reason": "stop"},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handle))
    assert (
        create_adapter("azure-dev", conf.provider_config("azure-dev"), client)
        .complete(REQUEST)
        .text
        == "ok"
    )
    assert "openrouter" in conf.provider_names()
    with pytest.raises(ConfigError, match="--model"):
        create_adapter("openrouter", conf.provider_config("openrouter"), client)


def test_json_native_profile_and_no_legacy_key_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "legacy-secret")
    conf = ProviderConfig.model_validate(
        {
            "api": "json",
            "endpoint": "http://127.0.0.1:5000/invoke",
            "model": "m",
            "json_api": {
                "request": {
                    "model": "{model}",
                    "input": {"text": "{prompt}", "limit": "{max_output_tokens}"},
                },
                "response": {
                    "text": "/0/answer~1text",
                    "input_tokens": "/0/tokens/in",
                    "output_tokens": "/0/tokens/out",
                    "finish_reason": "/0/status",
                    "finish_map": {"done": "stop"},
                },
            },
        }
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert json.loads(request.content)["input"] == {"text": "SYS\n\nUSER", "limit": 128}
        return httpx.Response(
            200, json=[{"answer/text": ["a", "b"], "tokens": {"in": 5, "out": 2}, "status": "done"}]
        )

    adapter = create_adapter("native", conf, httpx.Client(transport=httpx.MockTransport(handle)))
    answer = adapter.complete(REQUEST)
    assert (answer.text, answer.usage.input, answer.usage.output, answer.finish_reason) == (
        "ab",
        5,
        2,
        "stop",
    )


@pytest.mark.parametrize("api", ["chat_completions", "openai"])
def test_sse_assembles_text_usage_and_inert_tool_proposals(api: str) -> None:
    settings = ProviderConfig(api=api, base_url="https://example.invalid", model="m", stream=True)
    tool = LLMTool("spice_rc", "suggest an RC plan", {"type": "object"})

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        assert "tools" in body
        chunks: list[dict[str, Any]]
        if api == "openai":
            chunks = [
                {
                    "type": "response.completed",
                    "response": {
                        "status": "completed",
                        "model": "m",
                        "usage": {"input_tokens": 5, "output_tokens": 3},
                        "output": [
                            {"type": "message", "content": [{"type": "output_text", "text": "ok"}]},
                            {
                                "type": "function_call",
                                "name": "spice_rc",
                                "call_id": "c1",
                                "arguments": "{}",
                            },
                        ],
                    },
                }
            ]
        else:
            chunks = [
                {
                    "choices": [
                        {
                            "delta": {
                                "content": "o",
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "c1",
                                        "function": {"name": "spice_rc", "arguments": "{"},
                                    },
                                ],
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "content": "k",
                                "tool_calls": [
                                    {"index": 0, "function": {"arguments": "}"}},
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 3}},
            ]
        data = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
        return httpx.Response(
            200, content=data + "data: [DONE]\n\n", headers={"content-type": "text/event-stream"}
        )

    adapter = create_adapter("test", settings, httpx.Client(transport=httpx.MockTransport(handle)))
    result = adapter.complete(LLMRequest("SYS", "USER", 128, tools=(tool,)))
    assert result.text == "ok" and result.usage.output == 3
    assert result.tool_proposals == (ToolProposal("c1", "spice_rc", "{}"),)


def test_export_prompt_without_api_key(tmp_path: Path) -> None:
    context = tmp_path / "source.txt"
    context.write_text("Observed 1 kΩ.", encoding="utf-8")
    run = CliRunner().invoke(
        app,
        [
            "run",
            "--provider",
            "openrouter",
            "--export-prompt",
            "--context",
            str(context),
            "Plan an ngspice run",
        ],
    )
    assert run.exit_code == 0, run.output
    data = json.loads(run.stdout)
    assert "## Task: circuit_simulation" in data["system"]
    assert "Observed 1 kΩ." in data["user"]
