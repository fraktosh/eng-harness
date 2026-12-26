"""Assemble the smallest system prompt that carries the selected context."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from eng_harness.core.budget import TokenBudgeter
from eng_harness.core.router import Selection
from eng_harness.core.tokens import TokenCounter
from eng_harness.errors import BudgetExceededError, DomainError
from eng_harness.models import PRIMITIVES_CAP
from eng_harness.registry import Registry

DIRECTIVE = """\
Research-terse mode. No greeting, preamble, restating, meta-commentary, or closing offer.
Lead with the result; equations and tables before prose; fragments fine.
List assumptions as A1, A2, ... and cite them where used. Give units.
Never invent references, data, or properties: write "unverified" or "not given".
If an input is missing, assume a labeled value and proceed."""

_FENCE = re.compile(r"(^```.*?^```[^\S\n]*$)", re.MULTILINE | re.DOTALL)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def compress(markdown: str) -> str:
    """Strip HTML comments and redundant whitespace, leaving fenced blocks untouched."""
    parts = _FENCE.split(markdown.replace("\r\n", "\n"))
    for i in range(0, len(parts), 2):  # odd indices are fences
        text = _COMMENT.sub("", parts[i])
        text = re.sub(r"(?<=\S)[ \t]+", " ", text)  # inner runs; indentation survives
        text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
        parts[i] = re.sub(r"\n{2,}", "\n", text)
    return "".join(parts).strip()


@dataclass(frozen=True)
class CompiledPrompt:
    text: str
    tokens: int
    #: Tokens each domain contributed.
    by_domain: dict[str, int]
    #: The selection that was actually compiled.
    selection: Selection
    #: Skills removed to fit the global budget, as ``domain/skill``.
    dropped: tuple[str, ...] = ()


class PromptCompiler:
    def __init__(
        self,
        registry: Registry,
        counter: TokenCounter,
        budgeter: TokenBudgeter,
        max_tokens: int = 1500,
    ) -> None:
        self._registry = registry
        self._counter = counter
        self._budgeter = budgeter
        self._max_tokens = max_tokens

    def compile(self, selection: Selection) -> CompiledPrompt:
        """Build the prompt, dropping the weakest skills if the total is over budget."""
        dropped: list[str] = []
        while True:
            text, by_domain = self._assemble(selection)
            tokens = self._counter.count(text)
            if tokens <= self._max_tokens:
                break
            if not selection.skills:
                raise BudgetExceededError(
                    f"system prompt needs {tokens} tokens, over the limit of {self._max_tokens}"
                )
            weakest = selection.skills[-1]
            dropped.append(f"{weakest.domain}/{weakest.name}")
            selection = replace(selection, skills=selection.skills[:-1])
        for domain_id in selection.domains:
            limit = self._registry.get(domain_id).manifest.token_budget
            self._budgeter.check(f"domain '{domain_id}'", by_domain[domain_id], limit)
        return CompiledPrompt(text, tokens, by_domain, selection, tuple(dropped))

    def _assemble(self, selection: Selection) -> tuple[str, dict[str, int]]:
        sections = [DIRECTIVE]
        by_domain: dict[str, int] = defaultdict(int)

        def add(domain_id: str, title: str, body: str) -> None:
            section = f"## {title}\n{compress(body)}"
            sections.append(section)
            by_domain[domain_id] += self._counter.count(section)

        for domain_id in self._with_dependencies(selection.domains):
            body = self._registry.get(domain_id).primitives()
            self._budgeter.check(
                f"{domain_id}/primitives.md",
                self._counter.count(compress(body)),
                PRIMITIVES_CAP - 1,
            )
            add(domain_id, domain_id, body)
        for ref in selection.skills:
            add(ref.domain, f"Task: {ref.name}", self._registry.get(ref.domain).skill(ref.name))
        seen: set[tuple[str, str]] = set()
        for ref in selection.skills:
            domain = self._registry.get(ref.domain)
            spec = domain.manifest.skill(ref.name)
            if spec and spec.output_schema and (ref.domain, spec.output_schema) not in seen:
                seen.add((ref.domain, spec.output_schema))
                title = f"Output format: {ref.name}"
                add(ref.domain, title, domain.schema(spec.output_schema))
        return "\n\n".join(sections), dict(by_domain)

    def _with_dependencies(self, domain_ids: tuple[str, ...]) -> list[str]:
        """Dependencies first, each domain once. Cycles are an error."""
        order: list[str] = []

        def visit(domain_id: str, trail: tuple[str, ...]) -> None:
            if domain_id in trail:
                raise DomainError(f"dependency cycle: {' -> '.join((*trail, domain_id))}")
            for dep in self._registry.get(domain_id).manifest.dependencies:
                visit(dep, (*trail, domain_id))
            if domain_id not in order:
                order.append(domain_id)

        for domain_id in domain_ids:
            visit(domain_id, ())
        return order
