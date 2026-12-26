"""Exceptions that the CLI reports without a traceback."""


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
