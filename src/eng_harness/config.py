"""Typed configuration loaded from ``config.yaml``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from eng_harness.errors import ConfigError

ProviderName = str
ProviderAPI = Literal["anthropic", "openai", "gemini", "chat_completions", "json"]
FinishReason = Literal["stop", "length", "refusal", "other"]
JSONPointer = Annotated[str, StringConstraints(pattern=r"^(?:/(?:[^~/]|~[01])*)*$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JSONResponseConfig(_Strict):
    text: JSONPointer
    model: JSONPointer | None = None
    input_tokens: JSONPointer | None = None
    output_tokens: JSONPointer | None = None
    cached_tokens: JSONPointer | None = None
    finish_reason: JSONPointer | None = None
    finish_map: dict[str, FinishReason] = Field(default_factory=dict)


class JSONConfig(_Strict):
    request: dict[str, Any]
    response: JSONResponseConfig


class ProviderConfig(_Strict):
    model: str | None = None
    api: ProviderAPI | None = None
    base_url: str | None = None
    #: Full URL, overriding the adapter's standard path. May contain {model}.
    endpoint: str | None = None
    #: Name of the environment variable that holds the key (never the key itself).
    api_key_env: str | None = None
    #: Override the adapter's auth header. Authorization uses the Bearer scheme.
    api_key_header: str | None = None
    token_parameter: Literal["max_tokens", "max_completion_tokens"] | None = None
    system_role: Literal["system", "developer", "user"] | None = None
    json_api: JSONConfig | None = None
    stream: bool | None = None
    timeout_seconds: float | None = Field(default=None, gt=0)
    max_attempts: int | None = Field(default=None, ge=1, le=5)
    #: Overrides the global ``max_output_tokens`` for this provider.
    max_output_tokens: int | None = Field(default=None, ge=1)
    #: Merged into the request, for provider features the harness does not model.
    extra_body: dict[str, Any] = Field(default_factory=dict)
    extra_headers: dict[str, str] = Field(default_factory=dict)


class BudgetConfig(_Strict):
    max_system_tokens: int = Field(default=1500, ge=100)
    on_exceed: Literal["fail", "warn"] = "fail"


class CacheConfig(_Strict):
    enabled: bool = True
    dir: Path = Path(".eng-harness/cache")
    ttl_days: float = Field(default=30, gt=0)


class ExecutionConfig(_Strict):
    enabled: bool = False
    transport: Literal["direct", "stdio", "http"] = "direct"
    endpoint: str | None = None
    allow: set[str] = Field(default_factory=set)
    evidence_dir: Path = Path(".eng-harness/evidence")
    timeout_seconds: float = Field(default=5.0, gt=0, le=30)


def _default_providers() -> dict[ProviderName, ProviderConfig]:
    return {
        "anthropic": ProviderConfig(model="claude-opus-5-6"),
        "openai": ProviderConfig(model="gpt-6.2-sol"),
        "gemini": ProviderConfig(model="gemini-3.8-flash"),
        "local": ProviderConfig(model="llama3.1", max_output_tokens=4096),
    }


_CHAT_ENDPOINTS = {
    "cerebras": ("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY"),
    "deepinfra": ("https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "fireworks": ("https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini-chat": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "huggingface": ("https://router.huggingface.co/v1", "HF_TOKEN"),
    "minimax": ("https://api.minimax.io/v1", "MINIMAX_API_KEY"),
    "mistral": ("https://api.mistral.ai/openai/v1", "MISTRAL_API_KEY"),
    "moonshot": ("https://api.moonshot.ai/v1", "MOONSHOT_API_KEY"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
    "openai-chat": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "qwen": ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY"),
    "together": ("https://api.together.ai/v1", "TOGETHER_API_KEY"),
    "vercel-gateway": ("https://ai-gateway.vercel.sh/v1", "AI_GATEWAY_API_KEY"),
    "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
    "zai": ("https://api.z.ai/api/paas/v4", "ZAI_API_KEY"),
}


class Config(_Strict):
    provider: ProviderName = "anthropic"
    providers: dict[ProviderName, ProviderConfig] = Field(default_factory=_default_providers)
    max_output_tokens: int = Field(default=16000, ge=1)
    effort: str | None = None
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    domain_dirs: list[Path] = Field(default_factory=list)

    def provider_names(self) -> list[ProviderName]:
        return sorted(self.providers.keys() | _default_providers().keys() | _CHAT_ENDPOINTS.keys())

    def provider_config(self, name: ProviderName) -> ProviderConfig:
        configured = self.providers.get(name)
        builtin = _default_providers().get(name)
        if name in _CHAT_ENDPOINTS:
            base_url, key_env = _CHAT_ENDPOINTS[name]
            defaults = ProviderConfig(
                api="chat_completions", base_url=base_url, api_key_env=key_env
            )
            if name == "openai-chat":
                defaults = defaults.model_copy(update={"token_parameter": "max_completion_tokens"})
            if configured:
                return defaults.model_copy(
                    update={
                        field: getattr(configured, field) for field in configured.model_fields_set
                    }
                )
            return defaults
        if builtin is not None:
            return configured or builtin
        if configured is None:
            raise ConfigError(f"unknown provider '{name}' (see eng-harness providers)")
        if not (configured.base_url or configured.endpoint):
            raise ConfigError(f"provider '{name}' needs base_url or endpoint")
        return configured.model_copy(update={"api": configured.api or "chat_completions"})


def load_config(path: Path | None = None) -> Config:
    """Load ``path``, else ``$ENG_HARNESS_CONFIG``, else ``./config.yaml``, else defaults."""
    env = os.environ.get("ENG_HARNESS_CONFIG")
    explicit = path or (Path(env) if env else None)
    source = explicit or Path("config.yaml")
    if not source.is_file():
        if explicit:
            raise ConfigError(f"config file not found: {source}")
        return Config()
    try:
        return Config.model_validate(yaml.safe_load(source.read_text(encoding="utf-8")) or {})
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"{source}: {exc}") from exc
