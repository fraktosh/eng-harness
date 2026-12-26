"""LLM provider adapters."""

from __future__ import annotations

from eng_harness.adapters.anthropic import AnthropicAdapter
from eng_harness.adapters.base import BaseLLMAdapter, LLMRequest, LLMResponse
from eng_harness.adapters.gemini import GeminiAdapter
from eng_harness.adapters.local import LocalAdapter
from eng_harness.adapters.openai import OpenAIAdapter
from eng_harness.config import ProviderConfig, ProviderName

ADAPTERS: dict[ProviderName, type[BaseLLMAdapter]] = {
    "anthropic": AnthropicAdapter,
    "openai": OpenAIAdapter,
    "gemini": GeminiAdapter,
    "local": LocalAdapter,
}


def create_adapter(provider: ProviderName, config: ProviderConfig) -> BaseLLMAdapter:
    return ADAPTERS[provider](config)


__all__ = ["ADAPTERS", "BaseLLMAdapter", "LLMRequest", "LLMResponse", "create_adapter"]
