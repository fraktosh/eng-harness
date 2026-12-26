"""SPICE value parsing: ``1k``, ``4.7u``, ``2.2meg``, and rendering values back for reports."""

from __future__ import annotations

import re

from eng_harness.errors import ConfigError

#: Multipliers in SPICE order, longest prefix first so ``meg`` wins over ``m``.
_SUFFIXES: tuple[tuple[str, float], ...] = (
    ("meg", 1e6),
    ("mil", 25.4e-6),
    ("t", 1e12),
    ("g", 1e9),
    ("k", 1e3),
    ("m", 1e-3),
    ("u", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
)

_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
#: ``2k2`` means 2.2 k, as component values are printed. SPICE case rules still apply, so
#: ``1m5`` is 1.5 milli and 1.5 mega must be written ``1meg5`` or ``1.5meg``.
_EMBEDDED = re.compile(
    r"^([+-]?)(\d+)(meg|mil|[tgkmunpf])(\d+)$", re.IGNORECASE
)

_DISPLAY = (
    ("G", 1e9),
    ("M", 1e6),
    ("k", 1e3),
    ("", 1.0),
    ("m", 1e-3),
    ("µ", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
)


def parse_si(text: str) -> float:
    """Parse a SPICE value such as ``1k``, ``4.7uF``, ``2.2meg``, ``-3.3`` or ``1e-3``."""
    stripped = text.strip()
    if not stripped:
        raise ConfigError("empty value")
    # 4n7 / 2k2 / 1M5: the prefix doubles as the decimal point.
    embedded = _EMBEDDED.match(stripped)
    if embedded is not None:
        sign, whole, prefix, fraction = embedded.groups()
        return parse_si(f"{sign}{whole}.{fraction}{prefix}")
    match = _NUMBER.match(stripped)
    if match is None:
        raise ConfigError(f"'{text}' is not a number")
    head = float(match.group())
    rest = stripped[match.end() :].strip()
    if not rest:
        return head
    lower = rest.lower()
    for suffix, scale in _SUFFIXES:
        if lower.startswith(suffix):
            tail = lower[len(suffix) :]
            # Only unit letters may follow; anything else is a typo worth rejecting.
            if tail.isalpha() or not tail:
                return head * scale
    raise ConfigError(f"'{text}': unknown suffix '{rest}'")


def with_unit(text: str, unit: str) -> str:
    """Join a formatted value and its unit: ``1.592 kHz``, ``31.83 Hz``."""
    if not unit:
        return text
    return text + unit if text.endswith(" ") else f"{text} {unit}"


def format_si(value: float) -> str:
    """Render a value with an SI prefix, for reports: ``1.0 k``, ``100 n``, ``-3.01``."""
    if value != value or value in (float("inf"), float("-inf")):  # NaN or infinite
        return f"{value}"
    magnitude = abs(value)
    if magnitude == 0 or 1e-15 <= magnitude < 1e15:
        for suffix, scale in _DISPLAY:
            if magnitude >= scale:
                return f"{value / scale:.4g} {suffix}".strip()
    return f"{value:.4e}"
