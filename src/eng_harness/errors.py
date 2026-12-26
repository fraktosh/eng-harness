"""Exceptions that the CLI reports without a traceback."""

from collections.abc import Sequence


class HarnessError(Exception):
    """Base class for expected, user-facing failures."""


class DomainError(HarnessError):
    """A domain folder is missing, malformed, or inconsistent."""


class BudgetExceededError(HarnessError):
    """A prompt or module is over its token limit."""


class ConfigError(HarnessError):
    """The configuration file or environment is invalid."""


class AdapterError(HarnessError):
    """A provider call failed."""


class ToolMissingError(HarnessError):
    """An external program the harness drives is not installed.

    The message names the tool and the commands that install it, because "not found" without a
    next step is not an error message.
    """

    def __init__(self, tool: str, hints: Sequence[str]) -> None:
        self.tool = tool
        self.hints = tuple(hints)
        detail = "".join(f"\n  {hint}" for hint in self.hints)
        super().__init__(f"{tool} is not installed.{detail}")


class NetlistError(HarnessError):
    """A netlist is malformed, or carries something the harness refuses to execute."""


class SimulationError(HarnessError):
    """ngspice failed: a non-zero exit, a crash, or an error in its log."""


class SpiceOutputError(HarnessError):
    """A simulator raw file could not be read."""


class KicadError(HarnessError):
    """A KiCad file could not be parsed, or a check found something that must be fixed."""
