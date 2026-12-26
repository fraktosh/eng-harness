"""Boilerplate for ``eng-harness add-domain``. The result validates as generated."""

from __future__ import annotations

import re
from pathlib import Path

from eng_harness.errors import DomainError

_FILES = {
    "manifest.yaml": """\
id: {id}
name: {title}
description: One line on what this field covers.
triggers:            # subject keywords; must not repeat another domain's
  - {phrase}
token_budget: 1000   # cap for primitives + skills + schemas in one prompt
dependencies: []     # ids of domains whose primitives this one builds on
skills:
  - name: literature_synthesis
    description: Compare sources and state what they support.
    triggers: [literature, review, survey, compare, state of the art]
    output_schema: comparison_matrix.md
""",
    "primitives.md": """\
<!-- Comments are stripped before use. Keep this file under 300 tokens and include only what
a model gets wrong or leaves ambiguous: units, sign conventions, notation, validity limits. -->
- Units: SI; convert inputs first and state the original unit.
- Notation: define each symbol at first use; state sign conventions.
- Report validity range and uncertainty with every correlation or property value.
""",
    "skills/literature_synthesis.md": """\
<!-- One workflow per file, written as steps. -->
1. Fix scope: question, conditions, inclusion criteria.
2. Extract per source: method, conditions, result with units and uncertainty, limits.
3. Normalize units and definitions before comparing; flag results that are not comparable.
4. Separate agreement, conflict (with likely cause), and gaps.
5. Cite only supplied or verifiable sources; mark the rest "unverified".
""",
    "schemas/comparison_matrix.md": """\
| Source | Method | Conditions | Result (units) | Limits |
|---|---|---|---|---|

Then: Consensus / Conflicts / Gaps, one line each.
""",
}


def add_domain(name: str, root: Path) -> Path:
    """Create ``root/name``. Never overwrites an existing folder."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise DomainError(f"'{name}': use lowercase letters, digits, and underscores")
    folder = root / name
    if folder.exists():
        raise DomainError(f"{folder} already exists")
    phrase = name.replace("_", " ")
    for relative, template in _FILES.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        text = template.format(id=name, title=phrase.title(), phrase=phrase)
        path.write_text(text, encoding="utf-8", newline="\n")
    return folder
