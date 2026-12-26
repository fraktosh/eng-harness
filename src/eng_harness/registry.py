"""Domain discovery. Manifests are read up front, prose only when requested."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from eng_harness.errors import DomainError
from eng_harness.models import Manifest


def builtin_domains_dir() -> Path:
    """Domains bundled in the wheel, or ``domains/`` of a source checkout."""
    package = Path(__file__).resolve().parent
    bundled = package / "_domains"
    return bundled if bundled.is_dir() else package.parents[1] / "domains"


def load_manifest(path: Path) -> Manifest:
    try:
        return Manifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise DomainError(f"{path}: cannot read manifest: {exc}") from exc
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'manifest'}: {e['msg']}" for e in exc.errors()
        )
        raise DomainError(f"{path}: {details}") from exc


@dataclass(frozen=True)
class Domain:
    """A manifest plus lazy access to the files next to it."""

    path: Path
    manifest: Manifest

    def _read(self, relative: str) -> str:
        try:
            return (self.path / relative).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise DomainError(f"{self.path / relative}: {exc}") from exc

    def primitives(self) -> str:
        return self._read("primitives.md")

    def skill(self, name: str) -> str:
        return self._read(f"skills/{name}.md")

    def schema(self, filename: str) -> str:
        return self._read(f"schemas/{filename}")


class Registry:
    """All installed domains. When ids collide, the earlier root wins."""

    def __init__(self, roots: Iterable[Path]) -> None:
        self._domains: dict[str, Domain] = {}
        for root in roots:
            if not root.is_dir():
                continue
            for manifest_path in sorted(root.glob("*/manifest.yaml")):
                manifest = load_manifest(manifest_path)
                domain = Domain(manifest_path.parent, manifest)
                self._domains.setdefault(manifest.id, domain)

    @classmethod
    def discover(cls, extra: Iterable[Path] = ()) -> Registry:
        """Search configured folders, then ``./domains``, then the built-in domains."""
        return cls([*extra, Path.cwd() / "domains", builtin_domains_dir()])

    def __iter__(self) -> Iterator[Domain]:
        return iter(sorted(self._domains.values(), key=lambda d: d.manifest.id))

    def __len__(self) -> int:
        return len(self._domains)

    def get(self, domain_id: str) -> Domain:
        try:
            return self._domains[domain_id]
        except KeyError:
            known = ", ".join(sorted(self._domains)) or "none"
            raise DomainError(f"unknown domain '{domain_id}' (installed: {known})") from None
