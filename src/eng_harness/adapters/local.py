"""Default local Chat Completions profile, compatible with Ollama and other servers."""

from __future__ import annotations

from eng_harness.adapters.chat import ChatCompletionsAdapter


class LocalAdapter(ChatCompletionsAdapter):
    default_base_url = "http://localhost:11434/v1"
    default_key_env = "LOCAL_LLM_API_KEY"
