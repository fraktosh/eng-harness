"""Token limits before a call and usage accounting after it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from eng_harness.errors import BudgetExceededError


@dataclass(frozen=True)
class Usage:
    """Provider-reported tokens. ``cached`` is the part of ``input`` read from cache."""

    input: int = 0
    output: int = 0
    cached: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input + other.input, self.output + other.output, self.cached + other.cached
        )


@dataclass
class TokenBudgeter:
    """Enforces limits and sums usage over every call in one run."""

    on_exceed: Literal["fail", "warn"] = "fail"
    warnings: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    calls: int = 0

    def check(self, label: str, tokens: int, limit: int) -> None:
        """Fail or warn when ``label`` uses more than ``limit`` tokens."""
        if tokens <= limit:
            return
        message = f"{label} uses {tokens} tokens, over its limit of {limit}"
        if self.on_exceed == "fail":
            raise BudgetExceededError(message)
        self.warnings.append(message)

    def record(self, usage: Usage) -> None:
        self.usage += usage
        self.calls += 1
