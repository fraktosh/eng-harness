"""Parse ngspice ``.raw`` output: ASCII or binary, real or complex.

The raw file is the only place the real numbers live; the log is prose. Every measurement and
every verification downstream reads this structure, so the parser is strict about the header and
refuses a payload whose length does not match the declared shape instead of guessing.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass, field

from eng_harness.errors import SpiceOutputError

_HEADER_END = (b"Values:", b"Binary:")


@dataclass(frozen=True)
class Sample:
    """One complex sample. Real analyses store ``im == 0``."""

    re: float
    im: float = 0.0

    @property
    def magnitude(self) -> float:
        return math.hypot(self.re, self.im)

    @property
    def magnitude_db(self) -> float:
        """``20 log10|z|``, floored at -400 dB for a true zero."""
        magnitude = self.magnitude
        return -400.0 if magnitude <= 0 else 20.0 * math.log10(magnitude)

    @property
    def phase_deg(self) -> float:
        return math.degrees(math.atan2(self.im, self.re))


@dataclass(frozen=True)
class Plot:
    """A parsed plot: header fields plus one series per variable."""

    title: str
    plotname: str
    complex: bool
    ascii: bool
    variables: tuple[str, ...]
    points: int
    data: dict[str, tuple[Sample, ...]] = field(default_factory=dict)

    def series(self, name: str) -> tuple[Sample, ...] | None:
        return self.data.get(name)

    def real_series(self, name: str) -> list[float] | None:
        series = self.data.get(name)
        return None if series is None else [s.re for s in series]

    def last(self, name: str) -> Sample | None:
        series = self.data.get(name)
        return series[-1] if series else None

    def single(self, name: str) -> float | None:
        """The only value of a series, when the plot is an operating point."""
        series = self.data.get(name)
        if not series or len(series) != 1:
            return None
        return series[0].re


def _fail(message: str) -> SpiceOutputError:
    return SpiceOutputError(message)


def _split_header(raw: bytes) -> tuple[str, bytes, bool]:
    """Return the text header and the payload, split at ``Values:``/``Binary:``.

    ngspice writes ``Values:`` before an ASCII payload and ``Binary:`` before a binary one.
    Non-native volumes occasionally leave a stray AppleDouble prefix, so the marker is searched
    as a line rather than at a fixed offset.
    """
    offset = 0
    for line in raw.splitlines(keepends=True):
        marker = line.strip()
        if marker in _HEADER_END:
            try:
                header = raw[:offset].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _fail("the header is not valid UTF-8") from exc
            return header, raw[offset + len(line) :], marker == b"Values:"
        offset += len(line)
        if offset > 64 * 1024:  # a header this long is not a header
            break
    raise _fail("the file has no 'Values:' or 'Binary:' section")


def parse(raw: bytes) -> Plot:
    """Parse a ``.raw`` file into a :class:`Plot`."""
    header, payload, ascii_marker = _split_header(raw)
    fields: dict[str, str] = {}
    variables: list[str] = []
    collecting = False
    for line in header.splitlines():
        if collecting:
            if not line.strip():
                continue
            parts = line.split()
            if len(parts) < 2:
                raise _fail(f"unreadable variable line {line!r}")
            variables.append(parts[1])
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if key == "variables":
            collecting = True
            continue
        if key:
            fields[key] = value.strip()

    declared = _int_field(fields, ("no. variables",), "variable count")
    points = _int_field(fields, ("no. points",), "point count")
    if len(variables) != declared:
        raise _fail(f"header declares {declared} variables but lists {len(variables)}")
    if not variables:
        raise _fail("the plot has no variables")
    flags = fields.get("flags", "").lower().split()
    is_complex = "complex" in flags
    # The marker decides the encoding, not a guess from the bytes: a little-endian double can
    # easily begin with 0x33, which is the character '3'.
    is_ascii = ascii_marker or "ascii" in flags

    if is_ascii:
        series = _parse_ascii(payload, len(variables), points)
    else:
        series = _parse_binary(payload, len(variables), points, is_complex)
    return Plot(
        title=fields.get("title", ""),
        plotname=fields.get("plotname", ""),
        complex=is_complex,
        ascii=is_ascii,
        variables=tuple(variables),
        points=points,
        data={variables[index]: tuple(values) for index, values in enumerate(series)},
    )


def _int_field(fields: dict[str, str], names: Sequence[str], label: str) -> int:
    for name in names:
        raw = fields.get(name)
        if raw is None:
            continue
        try:
            return int(raw.split()[0])
        except (ValueError, IndexError) as exc:
            raise _fail(f"{label} {raw!r} is not a number") from exc
    raise _fail(f"the header has no 'No. {label}' line")


def _parse_ascii(payload: bytes, variables: int, points: int) -> list[list[Sample]]:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _fail("the ASCII payload is not valid UTF-8") from exc
    series: list[list[Sample]] = [[] for _ in range(variables)]
    expected = variables * points
    seen = 0
    for token in text.split():
        sample = _ascii_value(token)
        if sample is None:  # the point index
            continue
        if seen >= expected:
            raise _fail(f"the payload has more than {expected} values")
        series[seen % variables].append(sample)
        seen += 1
    if seen != expected:
        raise _fail(f"expected {expected} values for {points} points, found {seen}")
    return series


def _ascii_value(token: str) -> Sample | None:
    token = token.rstrip(",")
    if "," in token:
        re_text, _, im_text = token.partition(",")
        try:
            return Sample(float(re_text), float(im_text))
        except ValueError:
            return None
    if not any(marker in token for marker in (".", "e", "E")):
        return None  # a bare integer is the point index
    try:
        return Sample(float(token))
    except ValueError:
        return None


def _parse_binary(
    payload: bytes, variables: int, points: int, is_complex: bool
) -> list[list[Sample]]:
    per_sample = 16 if is_complex else 8
    expected = variables * points * per_sample
    if len(payload) < expected:
        raise _fail(f"expected {expected} bytes of binary data, found {len(payload)}")
    values = struct.unpack(f"<{expected // 8}d", payload[:expected])
    series: list[list[Sample]] = [[] for _ in range(variables)]
    cursor = 0
    for _ in range(points):
        for index in range(variables):
            re = values[cursor]
            cursor += 1
            im = 0.0
            if is_complex:
                im = values[cursor]
                cursor += 1
            series[index].append(Sample(re, im))
    return series
