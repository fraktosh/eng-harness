"""Select the domains and skills a prompt needs, using manifests only."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from eng_harness.errors import DomainError
from eng_harness.models import MAX_SKILLS
from eng_harness.registry import Domain, Registry

_WORD = re.compile(r"[^\W_]+")
MAX_DOMAINS = 2
#: A runner-up is loaded only if it scores at least this fraction of the winner.
RUNNER_UP_RATIO = 0.6


@dataclass(frozen=True)
class SkillRef:
    domain: str
    name: str


@dataclass(frozen=True)
class Selection:
    """Router output. ``skills`` is ordered best match first."""

    domains: tuple[str, ...] = ()
    skills: tuple[SkillRef, ...] = ()


def _stem(word: str) -> str:
    """Conflate common inflections: models/modeling -> model, compared -> compar."""
    if word.endswith("ies") and len(word) > 5:
        return word[:-3] + "y"
    for suffix in ("ing", "ed", "es"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    else:
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def stems(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(text.lower())]


def score(prompt_stems: Sequence[str], triggers: Iterable[str]) -> float:
    """Sum matched triggers. Each counts once; longer phrases are worth more."""
    haystack = f" {' '.join(prompt_stems)} "
    phrases = {tuple(stems(t)) for t in triggers}
    return sum(1 + 0.5 * (len(p) - 1) for p in phrases if p and f" {' '.join(p)} " in haystack)


class Router:
    def __init__(self, registry: Registry) -> None:
        self._registry = registry

    def route(
        self, prompt: str, domain: str | None = None, skills: Sequence[str] = ()
    ) -> Selection:
        """Explicit ``domain``/``skills`` always win; anything omitted is inferred.

        No match yields an empty selection: better no context than the wrong context.
        """
        if len(skills) > MAX_SKILLS:
            raise DomainError(f"at most {MAX_SKILLS} skills per prompt")
        words = stems(prompt)
        chosen = [self._registry.get(domain)] if domain else self._rank_domains(words, skills)
        if skills:
            refs = tuple(self._resolve(name, chosen) for name in skills)
        else:
            refs = self._rank_skills(words, chosen)
        return Selection(tuple(d.manifest.id for d in chosen), refs)

    def _rank_domains(self, words: list[str], skills: Sequence[str]) -> list[Domain]:
        candidates = [d for d in self._registry if all(d.manifest.skill(s) for s in skills)]
        if skills and not candidates:
            raise DomainError(f"no installed domain provides skill(s): {', '.join(skills)}")
        scored = [(score(words, d.manifest.triggers), d) for d in candidates]
        ranked = sorted((s for s in scored if s[0] > 0), key=lambda s: -s[0])
        if skills:
            if ranked:
                return [ranked[0][1]]
            if len(candidates) == 1:
                return candidates
            ids = ", ".join(d.manifest.id for d in candidates)
            raise DomainError(f"skill is ambiguous; pass --domain (one of: {ids})")

        subjects = [s for s in ranked if not s[1].manifest.cross_cutting]
        overlays = [s for s in ranked if s[1].manifest.cross_cutting]
        kept = [d for sc, d in subjects if sc >= RUNNER_UP_RATIO * subjects[0][0]]
        # A cross-cutting match (e.g. "latex") takes the second slot from a weaker subject.
        room = MAX_DOMAINS - 1 if overlays and kept else MAX_DOMAINS
        return (kept[:room] + [d for _, d in overlays])[:MAX_DOMAINS]

    @staticmethod
    def _rank_skills(words: list[str], domains: list[Domain]) -> tuple[SkillRef, ...]:
        """One domain: its best one or two skills. Two domains: the best skill of each."""
        per_domain = MAX_SKILLS if len(domains) == 1 else 1
        refs: list[SkillRef] = []
        for domain in domains:
            scored = [(score(words, s.triggers), s.name) for s in domain.manifest.skills]
            ranked = sorted((s for s in scored if s[0] > 0), key=lambda s: -s[0])
            refs += [
                SkillRef(domain.manifest.id, name)
                for sc, name in ranked[:per_domain]
                if sc >= RUNNER_UP_RATIO * ranked[0][0]
            ]
        return tuple(refs)

    @staticmethod
    def _resolve(name: str, domains: list[Domain]) -> SkillRef:
        for domain in domains:
            if domain.manifest.skill(name):
                return SkillRef(domain.manifest.id, name)
        available = ", ".join(s.name for d in domains for s in d.manifest.skills)
        raise DomainError(f"unknown skill '{name}' (available: {available})")
