from __future__ import annotations

import pytest
from conftest import MakeDomain, WordCounter

from eng_harness.core.budget import TokenBudgeter, Usage
from eng_harness.core.compiler import PromptCompiler
from eng_harness.core.router import Selection, SkillRef
from eng_harness.errors import BudgetExceededError
from eng_harness.registry import Registry

SELECTION = Selection(("aero",), (SkillRef("aero", "check"),))


def test_limit_is_inclusive() -> None:
    budgeter = TokenBudgeter()
    budgeter.check("m", 10, 10)
    with pytest.raises(BudgetExceededError, match="m uses 11 tokens, over its limit of 10"):
        budgeter.check("m", 11, 10)


def test_warn_mode_records_and_continues() -> None:
    budgeter = TokenBudgeter("warn")
    budgeter.check("m", 11, 10)
    assert len(budgeter.warnings) == 1


def test_usage_accumulates_over_calls() -> None:
    budgeter = TokenBudgeter()
    budgeter.record(Usage(10, 5, 2))
    budgeter.record(Usage(1, 1))
    assert (budgeter.usage, budgeter.calls) == (Usage(11, 6, 2), 2)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ({"primitives": "w " * 300}, "primitives.md uses 300"),
        ({"skill": "w " * 150, "token_budget": 100}, "domain 'aero'"),
    ],
)
def test_oversized_module_fails_or_warns(
    make_domain: MakeDomain, counter: WordCounter, content: dict[str, object], message: str
) -> None:
    registry = Registry([make_domain("aero", **content).parent])
    with pytest.raises(BudgetExceededError, match=message):
        PromptCompiler(registry, counter, TokenBudgeter("fail")).compile(SELECTION)
    lenient = TokenBudgeter("warn")
    PromptCompiler(registry, counter, lenient).compile(SELECTION)
    assert message in lenient.warnings[0]
