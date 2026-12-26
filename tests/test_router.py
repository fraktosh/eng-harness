from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from conftest import REPO, MakeDomain

from eng_harness.core.router import Router, SkillRef, score, stems
from eng_harness.errors import DomainError
from eng_harness.registry import Domain, Registry

QUERIES = yaml.safe_load((REPO / "benchmarks/queries.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def router() -> Router:
    return Router(Registry([REPO / "domains"]))


@pytest.mark.parametrize("case", QUERIES, ids=lambda c: c["prompt"][:40])
def test_labelled_queries(router: Router, case: dict[str, object]) -> None:
    selection = router.route(str(case["prompt"]))
    assert list(selection.domains) == case["domains"]
    assert [s.name for s in selection.skills] == case["skills"]


def test_unrelated_prompt_loads_nothing(router: Router) -> None:
    selection = router.route("Suggest a birthday gift for my aunt")
    assert (selection.domains, selection.skills) == ((), ())


def test_explicit_flags_override_inference(router: Router) -> None:
    selection = router.route("Compare fouling models", "eecs", ["derivation_check"])
    assert selection.domains == ("eecs",)
    assert selection.skills == (SkillRef("eecs", "derivation_check"),)


def test_domain_only_still_infers_skill(router: Router) -> None:
    assert router.route("verify this", "mech").skills == (SkillRef("mech", "derivation_check"),)


def test_skill_only_finds_its_domain(router: Router) -> None:
    assert router.route("hello", skills=["bib_cleanup"]).domains == ("tex",)


def test_ambiguous_skill_needs_domain(router: Router) -> None:
    with pytest.raises(DomainError, match="--domain"):
        router.route("hello", skills=["derivation_check"])


@pytest.mark.parametrize(
    ("domain", "skills"),
    [("nope", []), ("eecs", ["nope"]), (None, ["nope"]), ("eecs", ["a", "b", "c"])],
)
def test_bad_selection_is_rejected(router: Router, domain: str | None, skills: list[str]) -> None:
    with pytest.raises(DomainError):
        router.route("x", domain, skills)


def test_matching_uses_whole_words_and_inflections() -> None:
    assert score(stems("Comparing modeled valves"), ["compare", "models", "valve"]) == 3
    assert score(stems("a rosy microscope"), ["ros", "scope"]) == 0


def test_repeated_word_counts_once() -> None:
    assert score(stems("beam beam beam"), ["beam"]) == 1


def test_phrase_outweighs_single_word() -> None:
    assert score(stems("finite element"), ["finite element"]) > score(stems("beam"), ["beam"])


def test_weak_runner_up_is_not_loaded(make_domain: MakeDomain) -> None:
    make_domain("aero", triggers=["wing", "lift"])
    root = make_domain("bio", triggers=["cell"]).parent
    router = Router(Registry([root]))
    assert router.route("wing lift cell").domains == ("aero",)
    assert router.route("wing cell").domains == ("aero", "bio")


def test_cross_cutting_domain_joins_a_stronger_subject(make_domain: MakeDomain) -> None:
    make_domain("aero", triggers=["wing", "lift", "drag"])
    root = make_domain("fmt", triggers=["latex"], cross_cutting=True).parent
    assert Router(Registry([root])).route("wing lift drag latex").domains == ("aero", "fmt")


def test_routing_reads_no_domain_prose(monkeypatch: pytest.MonkeyPatch, router: Router) -> None:
    def fail(self: Domain, relative: str) -> str:
        raise AssertionError(f"read {relative} while routing")

    monkeypatch.setattr(Domain, "_read", fail)
    router.route("Verify stability of a PID controller")


def test_first_root_wins_on_id_collision(tmp_path: Path, make_domain: MakeDomain) -> None:
    override = make_domain("eecs", triggers=["zzz"]).parent
    registry = Registry([override, REPO / "domains"])
    assert registry.get("eecs").manifest.triggers == ["zzz"]
    assert len(registry) == 4
