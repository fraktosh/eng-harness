"""What the harness agrees to hand to ngspice.

An agent-generated netlist is untrusted input that will be executed. A SPICE deck can read files
(``.include``), run simulator commands (``.control``) and reach a shell (``!``), so validation is
an allowlist: anything not understood here is refused rather than forwarded.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from eng_harness.errors import NetlistError

#: Largest deck accepted, in bytes.
MAX_BYTES = 256 * 1024
#: Most device cards in one deck.
MAX_DEVICES = 500

#: Analysis cards the harness is willing to run.
ANALYSES = frozenset({"op", "tran", "ac", "dc", "noise", "tf", "sens", "four", "disto"})

#: Cards that shape the deck or the report but touch nothing outside the simulator.
SUPPORT = frozenset(
    {
        "model",
        "param",
        "ic",
        "nodeset",
        "temp",
        "options",
        "option",
        "print",
        "plot",
        "save",
        "savebias",
        "width",
        "end",
        "ends",
        "subckt",
        "global",
        "globalgnd",
        "meas",
        "measure",
        "func",
        "step",
        "if",
        "else",
        "elseif",
        "endif",
    }
)

#: Cards refused because they read the host filesystem or run commands.
REFUSED_CARDS = frozenset({"include", "inc", "lib", "load", "control", "endc", "csparam"})

#: Substrings that reach outside the simulator, wherever they appear.
REFUSED_SUBSTRINGS = ("system(", "exec(", "shell(", "sh(")

#: SPICE device letters.
DEVICE_LETTERS = frozenset("rclvidqmjxefghkstbuwaopn")


@dataclass(frozen=True)
class Netlist:
    """A validated deck."""

    text: str
    devices: int
    nodes: tuple[str, ...]
    analyses: tuple[str, ...]
    #: How many pins each node appears on, so "used once" means what it says.
    pin_counts: dict[str, int] = field(default_factory=dict, repr=False)

    def dangling_nodes(self) -> list[str]:
        """Nodes that appear on exactly one pin.

        SPICE usually answers a dangling node with a singular matrix, so this is worth saying
        before paying for a run.
        """
        return [
            name
            for name, count in self.pin_counts.items()
            if count < 2 and name not in ("0", "gnd")
        ]


def validate(raw: str) -> Netlist:
    """Validate a deck, returning :class:`Netlist` or raising :class:`NetlistError`."""
    if not raw.strip():
        raise NetlistError("the netlist is empty")
    if len(raw) > MAX_BYTES:
        raise NetlistError(f"{MAX_BYTES} bytes is the limit, this deck is {len(raw)}")
    text = raw.replace("\r\n", "\n")
    if "\r" in text:
        raise NetlistError("a bare carriage return is not a line ending")
    for character in text:
        if character.isprintable() or character in "\n\t":
            continue
        raise NetlistError(f"control character {ord(character):#04x} in the deck")

    devices = 0
    pin_counts: dict[str, int] = {}
    seen_analyses: list[str] = []
    saw_end = False

    for number, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("!"):
            raise NetlistError(f"line {number}: '!' shell escapes are refused")
        _check_substrings(stripped, number)
        if stripped.startswith("+"):  # continuation of the card above
            continue
        if stripped.startswith("."):
            card = stripped[1:].split()[0].lower() if stripped[1:].split() else ""
            if card in REFUSED_CARDS:
                raise NetlistError(
                    f"line {number}: .{card} is refused; the harness never lets a deck read the "
                    "host or run commands"
                )
            if card in ANALYSES:
                seen_analyses.append(card)
                continue
            if card in SUPPORT:
                if card == "end":
                    saw_end = True
                    break
                continue
            raise NetlistError(f"line {number}: unknown card .{card}")
        first = stripped[0].lower()
        if first not in DEVICE_LETTERS:
            raise NetlistError(
                f"line {number}: {stripped[0]!r} is neither a device, a comment nor a card"
            )
        devices += 1
        if devices > MAX_DEVICES:
            raise NetlistError(f"more than {MAX_DEVICES} devices")
        for node in _device_nodes(stripped):
            pin_counts[node] = pin_counts.get(node, 0) + 1

    if not saw_end:
        raise NetlistError("the deck must end with '.end'")
    if devices == 0:
        raise NetlistError("the deck has no devices")
    if not seen_analyses:
        raise NetlistError("the deck has no analysis card (.op, .ac, .tran, .dc)")
    return Netlist(text, devices, tuple(pin_counts), tuple(seen_analyses), pin_counts)


def _check_substrings(line: str, number: int) -> None:
    lower = line.lower()
    for banned in REFUSED_SUBSTRINGS:
        if banned in lower:
            raise NetlistError(f"line {number}: {banned!r} is refused")


def _device_nodes(line: str) -> list[str]:
    """Node names on one device card, by device type.

    Only the leading pins are known; value tokens and parameters are ignored, which is enough to
    detect dangling nodes without reimplementing a SPICE parser.
    """
    tokens = line.split()
    if len(tokens) < 3:
        return []
    letter = tokens[0][0].lower()
    pins = {
        "r": 2,
        "c": 2,
        "l": 2,
        "v": 2,
        "i": 2,
        "d": 2,
        "b": 2,
        "w": 2,
        "q": 3,
        "m": 3,
        "j": 3,
        "e": 4,
        "g": 4,
        "f": 2,
        "h": 2,
    }.get(letter)
    if letter == "x":
        pins = max(len(tokens) - 2, 0)
    if not pins:
        return []
    return [token for token in tokens[1 : 1 + pins] if not token.startswith("{")]
