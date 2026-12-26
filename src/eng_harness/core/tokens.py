"""Token counting with tiktoken's ``o200k_base``.

Other providers tokenize differently, so counts here are a consistent yardstick for
budgets. Per-run usage always comes from the provider's own response.
"""

from __future__ import annotations

import math
from functools import cached_property

import tiktoken

ENCODING = "o200k_base"


class TokenCounter:
    """Counts tokens; falls back to an estimate if the encoding cannot be downloaded."""

    @cached_property
    def _encoding(self) -> tiktoken.Encoding | None:
        try:
            return tiktoken.get_encoding(ENCODING)
        except Exception:  # tiktoken surfaces raw network errors on first, offline use
            return None

    @property
    def exact(self) -> bool:
        return self._encoding is not None

    def count(self, text: str) -> int:
        if self._encoding is None:
            return math.ceil(len(text) / 3)
        return len(self._encoding.encode(text, disallowed_special=()))
