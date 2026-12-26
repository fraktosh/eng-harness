"""Typed configuration loaded from ``config.yaml``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from eng_harness.errors import ConfigError

ProviderName = Literal["anthropic", "openai", "gemini", "local"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProviderConfig(_Strict):
    model: str
    base_url: str | None = None
    #: Name of the environment variable that holds the key (never the key itself).
    api_key_env: str | None = None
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


def _default_providers() -> dict[ProviderName, ProviderConfig]:
    return {
        "anthropic": ProviderConfig(model="claude-opus-5-6"),
        "openai": ProviderConfig(model="gpt-6.2-sol"),
        "gemini": ProviderConfig(model="gemini-3.8-flash"),
        "local": ProviderConfig(model="llama3.1", max_output_tokens=4096),
    }


class Config(_Strict):
    provider: ProviderName = "anthropic"
    providers: dict[ProviderName, ProviderConfig] = Field(default_factory=_default_providers)
    max_output_tokens: int = Field(default=16000, ge=1)
    effort: str | None = None
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    domain_dirs: list[Path] = Field(default_factory=list)

    def provider_config(self, name: ProviderName) -> ProviderConfig:
        return self.providers.get(name) or _default_providers()[name]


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
