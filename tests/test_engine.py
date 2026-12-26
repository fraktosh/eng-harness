from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import REPO, WordCounter
from typer.testing import CliRunner

from eng_harness import engine as engine_module
from eng_harness.adapters import LLMRequest, LLMResponse
from eng_harness.cli.main import app
from eng_harness.config import Config, load_config
from eng_harness.core.budget import Usage
from eng_harness.core.cache import DiskCache
from eng_harness.core.context import chunk, dedupe
from eng_harness.engine import DIGEST_SYSTEM, Engine
from eng_harness.errors import ConfigError
from eng_harness.registry import Registry

PROMPT = "Verify stability of the controller"


class FakeAdapter:
    def __init__(self, finish: str = "stop") -> None:
        self.requests: list[LLMRequest] = []
        self.finish = finish

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        text = "digest" if request.system == DIGEST_SYSTEM else "answer"
        return LLMResponse(text, Usage(10, 2), self.finish, "fake")  # type: ignore[arg-type]


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config.model_validate({"cache": {"dir": tmp_path / "cache"}})


def make(config: Config, adapter: FakeAdapter, **kwargs: Any) -> Engine:
    engine = Engine(config, Registry([REPO / "domains"]), adapter=adapter, **kwargs)  # type: ignore[arg-type]
    engine.counter = WordCounter()
    return engine


def test_second_identical_run_is_free(config: Config) -> None:
    adapter = FakeAdapter()
    first = make(config, adapter).run(PROMPT)
    second = make(config, adapter).run(PROMPT)
    assert (first.from_cache, first.usage, first.calls) == (False, Usage(10, 2), 1)
    assert (second.from_cache, second.usage, second.calls) == (True, Usage(), 0)
    assert second.response == first.response


def test_cache_misses_when_anything_changes(config: Config) -> None:
    adapter = FakeAdapter()
    make(config, adapter).run(PROMPT)
    make(config, adapter, model="other").run(PROMPT)
    make(config, adapter, provider="openai").run(PROMPT)
    make(config, adapter).run(PROMPT, effort="low")
    assert len(adapter.requests) == 4


def test_truncated_answers_are_not_cached(config: Config) -> None:
    adapter = FakeAdapter("length")
    make(config, adapter).run(PROMPT)
    make(config, adapter).run(PROMPT)
    assert len(adapter.requests) == 2


def test_digest_pays_once_per_chunk(config: Config) -> None:
    adapter = FakeAdapter()
    make(config, adapter).run(PROMPT, context=["long paper"], digest=True)
    result = make(config, adapter).run("Verify the PID gains", context=["long paper"], digest=True)
    assert [r.system == DIGEST_SYSTEM for r in adapter.requests] == [True, False, False]
    assert "digest" in adapter.requests[-1].user and "long paper" not in adapter.requests[-1].user
    assert result.calls == 1


def test_incomplete_digest_keeps_the_source(config: Config) -> None:
    adapter = FakeAdapter("length")
    make(config, adapter).run(PROMPT, context=["long paper"], digest=True)
    assert "long paper" in adapter.requests[-1].user


def test_context_dedupe_and_chunk() -> None:
    paragraph = "repeated paragraph " * 20
    assert dedupe([f"a\n\n{paragraph}", f"{paragraph}\n\nb", "a"]) == [
        f"a\n\n{paragraph}".strip(),
        "b",
        "a",
    ]
    text = "one two\n\nthree four\n\nfive"
    assert chunk(text, WordCounter(), 4) == ["one two\n\nthree four", "five"]


def test_cache_expiry_and_corruption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = DiskCache(tmp_path, ttl_days=1)
    key = cache.key(a=1)
    assert cache.get("n", key) is None
    cache.put("n", key, {"v": "ω"})
    assert cache.get("n", key) == {"v": "ω"}
    (path,) = tmp_path.rglob("*.json")
    path.write_text("{broken", encoding="utf-8")
    assert cache.get("n", key) is None
    cache.put("n", key, {"v": 1})
    monkeypatch.setattr("time.time", lambda: 1e12)
    assert cache.get("n", key) is None


def test_repo_config_matches_defaults() -> None:
    loaded = load_config(REPO / "config.yaml")
    assert loaded.provider == Config().provider
    assert {k: v.model for k, v in loaded.providers.items()} == {
        k: v.model for k, v in Config().providers.items()
    }


def test_bad_config(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("provder: openai", encoding="utf-8")
    with pytest.raises(ConfigError, match="provder"):
        load_config(path)
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.yaml")


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ENG_HARNESS_CONFIG", raising=False)
    return CliRunner()


def test_cli_dry_run_makes_no_call(cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "create_adapter", lambda *_: pytest.fail("called a model"))
    result = cli.invoke(
        app, ["run", "--auto", "--dry-run", "Compare heat exchanger fouling models"]
    )
    assert result.exit_code == 0
    assert "## che" in result.output and "## eecs" not in result.output


def test_cli_run_prints_answer_and_usage(cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "create_adapter", lambda *_: FakeAdapter())
    args = ["run", "-d", "eecs", "-s", "derivation_check", "--provider", "openai", PROMPT]
    result = cli.invoke(app, args)
    assert result.exit_code == 0
    assert "answer" in result.output and "in: 10" in result.output


@pytest.mark.parametrize(
    "args", [["--auto", "-d", "eecs", "x"], ["--provider", "nope", "x"], ["  "]]
)
def test_cli_rejects_bad_usage(cli: CliRunner, args: list[str]) -> None:
    assert cli.invoke(app, ["run", *args]).exit_code == 2


def test_cli_new_domain_works_without_code_changes(cli: CliRunner) -> None:
    assert cli.invoke(app, ["add-domain", "aero"]).exit_code == 0
    assert "aero" in cli.invoke(app, ["list"]).output
    result = cli.invoke(app, ["run", "--dry-run", "Review aero literature"])
    assert "## aero" in result.output and "## Task: literature_synthesis" in result.output
