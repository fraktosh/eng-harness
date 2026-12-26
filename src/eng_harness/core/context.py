"""Prepare literature passed with ``--context``: deduplicate and chunk."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from eng_harness.core.tokens import TokenCounter

CHUNK_TOKENS = 1500
#: Shorter paragraphs (headings, table rows, code) may legitimately repeat.
_MIN_DEDUPE_CHARS = 200


def with_context(prompt: str, documents: Sequence[str]) -> str:
    if not documents:
        return prompt.strip()
    sources = "\n".join(f'<source id="S{i}">\n{d}\n</source>' for i, d in enumerate(documents, 1))
    return f"{sources}\n\n{prompt.strip()}"


def dedupe(documents: Iterable[str]) -> list[str]:
    """Drop long paragraphs already seen in an earlier document or earlier in this one."""
    seen: set[str] = set()
    result: list[str] = []
    for document in documents:
        kept: list[str] = []
        for paragraph in re.split(r"\n\s*\n", document.replace("\r\n", "\n").strip()):
            fingerprint = " ".join(paragraph.split())
            if len(fingerprint) >= _MIN_DEDUPE_CHARS:
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
            kept.append(paragraph)
        if kept:
            result.append("\n\n".join(kept))
    return result


def chunk(document: str, counter: TokenCounter, limit: int = CHUNK_TOKENS) -> list[str]:
    """Group whole paragraphs into chunks of about ``limit`` tokens."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in document.split("\n\n"):
        tokens = counter.count(paragraph)
        if current and size + tokens > limit:
            chunks.append("\n\n".join(current))
            current, size = [], 0
        current.append(paragraph)
        size += tokens
    if current:
        chunks.append("\n\n".join(current))
    return chunks
