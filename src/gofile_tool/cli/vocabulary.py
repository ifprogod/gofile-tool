"""Shared frontend vocabulary and safe parser failures; no client imports."""

import argparse
from typing import Any, NoReturn

from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.errors import GofileError

FRONTEND_ALIASES = {
    "ck": "check",
    "profiles": "profile",
    "config": "profile",
    "pf": "profile",
    "q": "queue",
    "sk": "skill",
}
FRONTEND_NAMES = (
    "check",
    "ck",
    "profile",
    "profiles",
    "config",
    "pf",
    "queue",
    "q",
    "skill",
    "sk",
    "plugin",
    "mcp",
    "commands",
    "examples",
    "state",
)


def frontend_command(name: str) -> str:
    """Return the canonical frontend name for `name`."""
    return FRONTEND_ALIASES.get(name, name)


class FrontendParser(argparse.ArgumentParser):
    """Frontend parser that never echoes invalid arguments."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `argparse.ArgumentParser.__init__` copies `formatter_class` onto the instance, so a
        # class attribute alone would be ignored; inject it before the base constructor runs.
        kwargs.setdefault("formatter_class", GftHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with one fixed message that omits the input."""
        # argparse messages can contain an unknown option or its secret-bearing value.
        raise GofileError("INVALID_INPUT", "Invalid command arguments; use --help")
