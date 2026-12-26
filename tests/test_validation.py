from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO, MakeDomain, WordCounter

from eng_harness.core.tokens import TokenCounter
from eng_harness.errors import DomainError
from eng_harness.scaffold import add_domain
from eng_harness.validation import validate


def errors(root: Path) -> str:
    return "\n".join(validate(root, WordCounter()).errors)


def test_starter_domains_are_valid() -> None:
    counter = TokenCounter()
    if not counter.exact:
        pytest.skip("needs the tiktoken encoding")
    report = validate(REPO / "domains", counter)
    assert report.errors == []
    assert set(report.footprints) == {"eecs", "che", "mech", "tex"}


def test_script_exit_codes(make_domain: MakeDomain) -> None:
    script = str(REPO / "scripts/validate_domains.py")
    root = make_domain("aero").parent
    assert subprocess.run([sys.executable, script, str(root)]).returncode == 0
    (root / "aero/primitives.md").unlink()
    assert subprocess.run([sys.executable, script, str(root)]).returncode == 1


def test_duplicate_domain_triggers_after_stemming(make_domain: MakeDomain) -> None:
    make_domain("aero", triggers=["valves"])
    root = make_domain("bio", triggers=["Valve"]).parent
    assert "domain trigger 'valv' is repeated (aero, bio)" in errors(root)


def test_duplicate_skill_triggers(make_domain: MakeDomain) -> None:
    skills = [{"name": n, "description": "d", "triggers": ["verify"]} for n in ("one", "two")]
    assert "is repeated (one, two)" in errors(make_domain("aero", skills=skills).parent)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ({"primitives": "w " * 300}, "primitives.md: 300 tokens, limit 299"),
        ({"skill": "w " * 351}, "skills/check.md: 351 tokens"),
        ({"schema": "w " * 151}, "schemas/table.md: 151 tokens"),
        ({"skill": "w " * 150, "token_budget": 100}, "over its limit of 100"),
        ({"primitives": "<!-- only a comment -->"}, "primitives.md: empty"),
        ({"id": "other"}, "must match the folder name"),
        ({"dependencies": ["ghost"]}, "unknown dependency 'ghost'"),
        ({"dependencies": ["aero"]}, "dependency cycle"),
        ({"triggers": []}, "triggers"),
        ({"colour": "red"}, "colour"),
    ],
)
def test_problems_are_reported(
    make_domain: MakeDomain, content: dict[str, object], message: str
) -> None:
    assert message in errors(make_domain("aero", **content).parent)


def test_missing_and_orphan_files(make_domain: MakeDomain) -> None:
    folder = make_domain("aero")
    (folder / "skills/check.md").rename(folder / "skills/orphan.md")
    report = errors(folder.parent)
    assert "skills/orphan.md is not referenced" in report
    assert "check.md" in report


def test_folder_without_manifest(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    assert "cannot read manifest" in errors(tmp_path)


def test_scaffolded_domain_is_valid_and_never_overwrites(tmp_path: Path) -> None:
    add_domain("matsci", tmp_path)
    assert errors(tmp_path) == ""
    with pytest.raises(DomainError, match="already exists"):
        add_domain("matsci", tmp_path)


@pytest.mark.parametrize("name", ["../evil", "Aero", "", "a b"])
def test_scaffold_rejects_bad_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(DomainError):
        add_domain(name, tmp_path)
