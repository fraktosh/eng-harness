"""A small S-expression reader for KiCad files.

KiCad writes ``.kicad_sch``, ``.kicad_sym``, ``.kicad_mod`` and ``.net`` as nested
S-expressions. This reader keeps the shapes KiCad actually emits: unquoted atoms, quoted strings
with backslash escapes, and arbitrarily deep lists.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TypeAlias

from eng_harness.errors import KicadError


@dataclass(frozen=True)
class Atom:
    """An unquoted token: a number, a keyword, or a bare name."""

    value: str


@dataclass(frozen=True)
class Str:
    """A quoted string, already unescaped."""

    value: str


Node: TypeAlias = "Atom | Str | list[Node]"


def tokenize(text: str) -> Iterator[str]:
    """Split KiCad text into ``(``, ``)``, atoms and quoted strings."""
    index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if character in "()":
            yield character
            index += 1
        elif character.isspace():
            index += 1
        elif character == '"':
            index += 1
            chunk: list[str] = []
            while True:
                if index >= length:
                    raise KicadError("unterminated string in a KiCad file")
                current = text[index]
                if current == "\\" and index + 1 < length:
                    chunk.append(text[index + 1])
                    index += 2
                    continue
                if current == '"':
                    index += 1
                    break
                chunk.append(current)
                index += 1
            yield '"' + "".join(chunk)
        else:
            start = index
            while index < length and not text[index].isspace() and text[index] not in '()"':
                index += 1
            yield text[start:index]


def parse(text: str) -> list[Node]:
    """Parse one or more top-level forms."""
    stack: list[list[Node]] = []
    top: list[Node] = []
    for token in tokenize(text):
        if token == "(":
            stack.append([])
        elif token == ")":
            if not stack:
                raise KicadError("unbalanced ')' in a KiCad file")
            finished: Node = stack.pop()
            (stack[-1] if stack else top).append(finished)
        else:
            node: Node = Str(token[1:]) if token.startswith('"') else Atom(token)
            (stack[-1] if stack else top).append(node)
    if stack:
        raise KicadError("unbalanced '(' in a KiCad file")
    return top


def head(node: Node) -> str | None:
    """The keyword at the start of a list, e.g. ``symbol``."""
    if isinstance(node, list) and node:
        first = node[0]
        if isinstance(first, Atom):
            return first.value
    return None


def children(node: Node, name: str) -> list[Node]:
    """Every immediate child list whose head is ``name``."""
    if not isinstance(node, list):
        return []
    return [child for child in node[1:] if head(child) == name]


def child(node: Node, name: str) -> Node | None:
    """The first immediate child list whose head is ``name``."""
    found = children(node, name)
    return found[0] if found else None


def text_of(node: Node) -> str | None:
    """The text of an atom or string node."""
    if isinstance(node, Atom | Str):
        return node.value
    return None


def values(node: Node) -> list[str]:
    """Every scalar inside ``node``, in order."""
    if isinstance(node, Atom | Str):
        return [node.value]
    if isinstance(node, list):
        return [value for item in node for value in values(item)]
    return []


def args(node: Node) -> list[str]:
    """Every scalar after the head keyword of a form."""
    if not isinstance(node, list):
        return []
    return [value for item in node[1:] for value in values(item)]


def property_of(node: Node, key: str) -> str | None:
    """Look up ``(property "key" "value" …)`` on a symbol or footprint."""
    for candidate in children(node, "property"):
        fields = args(candidate)
        if len(fields) >= 2 and fields[0] == key:
            return fields[1]
    return None


_SYMBOL_FORM = re.compile(r'^([ \t]+)\(symbol\s+"((?:[^"\\]|\\.)*)"', re.MULTILINE)


def symbol_names(text: str) -> tuple[str, ...]:
    """Names of the symbols a ``.kicad_sym`` library defines.

    A KiCad symbol library nests drawing units inside the symbol itself (``R_0_1``, ``R_1_1``),
    and both levels look identical apart from indentation. The first entry fixes the depth, and
    only entries at that exact depth are taken, so a library yields its real names and nothing
    else. Scanning by line keeps 200 MB of libraries at CSV-parsing speed; a full S-expression
    parse of every file costs tens of seconds for the same answer.
    """
    matches = _SYMBOL_FORM.findall(text)
    if not matches:
        return ()
    indent = matches[0][0]
    return tuple(name for level, name in matches if level == indent)
