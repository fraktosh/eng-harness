from __future__ import annotations

import pytest
from conftest import REPO, MakeDomain, WordCounter

from eng_harness.core.budget import TokenBudgeter
from eng_harness.core.compiler import DIRECTIVE, PromptCompiler, compress
from eng_harness.core.router import Selection, SkillRef
from eng_harness.errors import BudgetExceededError, DomainError
from eng_harness.registry import Registry


def compiler(registry: Registry, max_tokens: int = 10_000, mode: str = "fail") -> PromptCompiler:
    return PromptCompiler(registry, WordCounter(), TokenBudgeter(mode), max_tokens)  # type: ignore[arg-type]


def test_compress_strips_comments_and_whitespace() -> None:
    raw = "a   b  \r\n\r\n\r\n<!-- note\nmore -->\n  - nested   item\n"
    assert compress(raw) == "a b\n  - nested item"


def test_compress_keeps_fenced_code_verbatim() -> None:
    code = "```python\nx   =  1\n\n\n<!-- kept -->\n```"
    assert compress(f"text\n\n\n{code}\n") == f"text\n{code}"


def test_only_selected_modules_are_included() -> None:
    registry = Registry([REPO / "domains"])
    prompt = compiler(registry).compile(
        Selection(("eecs",), (SkillRef("eecs", "derivation_check"),))
    )
    assert prompt.text.startswith(DIRECTIVE)
    assert set(prompt.by_domain) == {"eecs"}
    for expected in ("## eecs", "## Task: derivation_check", "## Output format"):
        assert expected in prompt.text
    for absent in ("## che", "## tex", "paper_to_code"):
        assert absent not in prompt.text


def test_empty_selection_is_just_the_directive() -> None:
    assert compiler(Registry([])).compile(Selection()).text == DIRECTIVE


def test_output_is_deterministic() -> None:
    registry = Registry([REPO / "domains"])
    selection = Selection(("che", "tex"), (SkillRef("che", "process_model"),))
    assert compiler(registry).compile(selection) == compiler(registry).compile(selection)


def test_weakest_skill_is_dropped_to_fit(make_domain: MakeDomain) -> None:
    skills = [{"name": n, "description": "d", "triggers": [n]} for n in ("first", "second")]
    registry = Registry([make_domain("aero", skill="word " * 50, skills=skills).parent])
    selection = Selection(("aero",), (SkillRef("aero", "first"), SkillRef("aero", "second")))
    limit = len(DIRECTIVE.split()) + 70
    prompt = compiler(registry, limit).compile(selection)
    assert prompt.dropped == ("aero/second",)
    assert [s.name for s in prompt.selection.skills] == ["first"]
    assert prompt.tokens <= limit


def test_global_budget_is_hard_even_in_warn_mode(make_domain: MakeDomain) -> None:
    registry = Registry([make_domain("aero").parent])
    with pytest.raises(BudgetExceededError, match="limit of 5"):
        compiler(registry, 5, "warn").compile(Selection(("aero",)))


def test_dependencies_load_first_and_once(make_domain: MakeDomain) -> None:
    make_domain("base", primitives="- base rule")
    root = make_domain("aero", dependencies=["base"]).parent
    text = compiler(Registry([root])).compile(Selection(("aero", "base"))).text
    assert text.count("base rule") == 1
    assert text.index("## base") < text.index("## aero")


def test_dependency_cycle_is_an_error(make_domain: MakeDomain) -> None:
    make_domain("a1", dependencies=["b1"])
    root = make_domain("b1", dependencies=["a1"]).parent
    with pytest.raises(DomainError, match="cycle"):
        compiler(Registry([root])).compile(Selection(("a1",)))
