"""Checks that every domain folder follows the schema and stays within its token caps."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from eng_harness.core.budget import TokenBudgeter
from eng_harness.core.compiler import PromptCompiler, compress
from eng_harness.core.router import Selection, SkillRef, stems
from eng_harness.core.tokens import TokenCounter
from eng_harness.errors import DomainError, HarnessError
from eng_harness.models import MAX_SKILLS, PRIMITIVES_CAP, SCHEMA_CAP, SKILL_CAP, Manifest
from eng_harness.registry import Domain, Registry, load_manifest

#: Files that operating systems, not authors, put next to real ones: macOS AppleDouble
#: (``._name``, written on non-native volumes such as exFAT) and Windows thumbnails.
_JUNK_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})


def is_junk(path: Path) -> bool:
    """True for filesystem metadata that must never count as domain content."""
    name = path.name
    return name.startswith("._") or name.lower() in _JUNK_NAMES


@dataclass
class Footprint:
    """Token counts of one domain, as injected (comments and spare whitespace removed)."""

    primitives: int = 0
    skills: dict[str, int] = field(default_factory=dict)
    schemas: dict[str, int] = field(default_factory=dict)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    footprints: dict[str, Footprint] = field(default_factory=dict)


def footprint(domain: Domain, counter: TokenCounter) -> Footprint:
    def size(text: str) -> int:
        return counter.count(compress(text))

    specs = domain.manifest.skills
    return Footprint(
        size(domain.primitives()),
        {s.name: size(domain.skill(s.name)) for s in specs},
        {s.output_schema: size(domain.schema(s.output_schema)) for s in specs if s.output_schema},
    )


def validate(root: Path, counter: TokenCounter | None = None) -> Report:
    """Validate every folder in ``root`` and collect all problems rather than the first."""
    counter = counter or TokenCounter()
    report = Report()
    domains: list[Domain] = []
    folders = sorted(p for p in root.iterdir() if p.is_dir() and p.name[0] not in "._")
    if not folders:
        report.errors.append(f"{root}: no domain folders found")
    for folder in folders:
        try:
            domain = Domain(folder, load_manifest(folder / "manifest.yaml"))
        except DomainError as exc:
            report.errors.append(str(exc))
            continue
        domains.append(domain)
        report.errors += _check_files(domain)
        try:
            sizes = footprint(domain, counter)
        except DomainError as exc:
            report.errors.append(str(exc))
            continue
        report.footprints[domain.manifest.id] = sizes
        report.errors += _check_caps(domain.manifest.id, sizes)
    report.errors += _check_triggers(domains)
    report.errors += _check_dependencies(domains)
    if not report.errors:  # compiling only makes sense for well-formed domains
        report.errors += _check_budgets(Registry([root]), counter)
    return report


def _check_files(domain: Domain) -> list[str]:
    manifest, folder = domain.manifest, domain.path
    errors = []
    if manifest.id != folder.name:
        errors.append(f"{folder.name}: manifest id '{manifest.id}' must match the folder name")
    names = [s.name for s in manifest.skills]
    errors += [f"{folder.name}: duplicate skill '{n}'" for n in set(names) if names.count(n) > 1]
    expected = {
        "skills": {f"{n}.md" for n in names},
        "schemas": {s.output_schema for s in manifest.skills if s.output_schema},
    }
    for subfolder, listed in expected.items():
        present = {p.name for p in (folder / subfolder).glob("*") if p.is_file() and not is_junk(p)}
        errors += [
            f"{folder.name}: {subfolder}/{name} is not referenced in manifest.yaml"
            for name in sorted(present - listed)
        ]
    return errors


def _check_caps(domain_id: str, sizes: Footprint) -> list[str]:
    modules = [("primitives.md", sizes.primitives, PRIMITIVES_CAP - 1)]
    modules += [(f"skills/{n}.md", t, SKILL_CAP) for n, t in sizes.skills.items()]
    modules += [(f"schemas/{n}", t, SCHEMA_CAP) for n, t in sizes.schemas.items()]
    errors = [f"{domain_id}/{n}: {t} tokens, limit {cap}" for n, t, cap in modules if t > cap]
    errors += [f"{domain_id}/{n}: empty" for n, t, _ in modules if t == 0]
    return errors


def _check_triggers(domains: list[Domain]) -> list[str]:
    """Triggers must be unique after stemming, or routing would be ambiguous."""
    errors = []
    owners: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for domain in domains:
        manifest = domain.manifest
        for trigger in manifest.triggers:
            owners[tuple(stems(trigger))].append(manifest.id)
        within: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for skill in manifest.skills:
            for trigger in skill.triggers:
                within[tuple(stems(trigger))].append(skill.name)
        errors += [
            f"{manifest.id}: skill trigger '{' '.join(t)}' is repeated ({', '.join(names)})"
            for t, names in within.items()
            if len(names) > 1
        ]
    errors += [
        f"domain trigger '{' '.join(t)}' is repeated ({', '.join(ids)})"
        for t, ids in owners.items()
        if len(ids) > 1
    ]
    return errors


def _check_dependencies(domains: list[Domain]) -> list[str]:
    known = {d.manifest.id for d in domains}
    return [
        f"{d.manifest.id}: unknown dependency '{dep}'"
        for d in domains
        for dep in d.manifest.dependencies
        if dep not in known
    ]


def _check_budgets(registry: Registry, counter: TokenCounter) -> list[str]:
    """Compile each domain's heaviest skill combination against its token_budget."""
    errors = []
    for domain in registry:
        manifest = domain.manifest
        sizes = footprint(domain, counter)

        def weight(name: str, manifest: Manifest = manifest, sizes: Footprint = sizes) -> int:
            spec = manifest.skill(name)
            schema = spec.output_schema if spec else None
            return sizes.skills[name] + (sizes.schemas[schema] if schema else 0)

        heaviest = sorted(sizes.skills, key=weight, reverse=True)[:MAX_SKILLS]
        selection = Selection(
            (manifest.id,), tuple(SkillRef(manifest.id, name) for name in heaviest)
        )
        compiler = PromptCompiler(registry, counter, TokenBudgeter("fail"), max_tokens=10**6)
        try:
            compiler.compile(selection)
        except HarnessError as exc:
            errors.append(f"{manifest.id}: with skills {', '.join(heaviest)}: {exc}")
    return errors
