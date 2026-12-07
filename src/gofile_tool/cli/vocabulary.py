"""Shared frontend vocabulary and safe parser failures; no client imports."""

import argparse
from typing import NoReturn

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
    "commands",
    "examples",
)


def frontend_command(name: str) -> str:
    return FRONTEND_ALIASES.get(name, name)


class FrontendParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse messages can contain an unknown option or its secret-bearing value.
        raise GofileError("INVALID_INPUT", "Invalid command arguments; use --help")
