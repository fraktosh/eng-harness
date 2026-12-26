"""LLM provider adapters."""

from __future__ import annotations

import httpx

from eng_harness.adapters.anthropic import AnthropicAdapter
from eng_harness.adapters.base import BaseLLMAdapter, LLMRequest, LLMResponse, LLMTool, ToolProposal
from eng_harness.adapters.chat import ChatCompletionsAdapter
from eng_harness.adapters.gemini import GeminiAdapter
from eng_harness.adapters.json_api import JSONAdapter
from eng_harness.adapters.local import LocalAdapter
from eng_harness.adapters.openai import OpenAIAdapter
from eng_harness.config import ProviderConfig, ProviderName
from eng_harness.errors import ConfigError

ADAPTERS: dict[ProviderName, type[BaseLLMAdapter]] = {
    "anthropic": AnthropicAdapter,
    "openai": OpenAIAdapter,
    "gemini": GeminiAdapter,
    "local": LocalAdapter,
    "chat_completions": ChatCompletionsAdapter,
    "json": JSONAdapter,
}


def create_adapter(
    provider: ProviderName, config: ProviderConfig, client: httpx.Client | None = None
) -> BaseLLMAdapter:
    api = config.api or provider
    if api not in ADAPTERS:
        raise ConfigError(f"unknown provider API '{api}'")
    return ADAPTERS[api](config, client)


__all__ = [
    "ADAPTERS",
    "BaseLLMAdapter",
    "LLMRequest",
    "LLMResponse",
    "LLMTool",
    "ToolProposal",
    "create_adapter",
]
