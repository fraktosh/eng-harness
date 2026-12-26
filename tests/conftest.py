from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from eng_harness.core.tokens import TokenCounter

REPO = Path(__file__).resolve().parents[1]
MakeDomain = Callable[..., Path]


class WordCounter(TokenCounter):
    """One token per word: deterministic, offline, and easy to reason about."""

    exact = True

    def count(self, text: str) -> int:
        return len(text.split())


@pytest.fixture
def counter() -> WordCounter:
    return WordCounter()


@pytest.fixture
def make_domain(tmp_path: Path) -> MakeDomain:
    """Write a valid domain into ``tmp_path/domains``; keyword arguments edit the manifest."""

    def make(
        name: str,
        primitives: str = "- SI units.",
        skill: str = "1. Do it.",
        schema: str | None = None,
        **manifest: object,
    ) -> Path:
        folder = tmp_path / "domains" / name
        (folder / "skills").mkdir(parents=True)
        data: dict[str, object] = {
            "id": name,
            "name": name.title(),
            "description": "test domain",
            "triggers": [name],
            "skills": [{"name": "check", "description": "d", "triggers": ["verify"]}],
        }
        if schema is not None:
            data["skills"][0]["output_schema"] = "table.md"  # type: ignore[index]
            (folder / "schemas").mkdir()
            (folder / "schemas/table.md").write_text(schema, encoding="utf-8")
        data |= manifest
        (folder / "manifest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
        (folder / "primitives.md").write_text(primitives, encoding="utf-8")
        for entry in data["skills"]:  # type: ignore[attr-defined]
            (folder / f"skills/{entry['name']}.md").write_text(skill, encoding="utf-8")
        return folder

    return make
