"""Command and alias tables plus the parser result type."""

import argparse
import sys
from collections.abc import Iterable
from typing import Any, NoReturn, Optional, TypeVar, overload

from gofile_tool.cli.output import HelpStream
from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.errors import GofileError

# Mirrors argparse's own unconstrained TypeVar so the overload override stays compatible.
_N = TypeVar("_N")

ALIASES = {
    "i": "info",
    "ls": "info",
    "dl": "download",
    "up": "upload",
    "rm": "delete",
    "d": "download",
    "u": "upload",
    "reconcile": "job-reconcile",
    "enc": "encrypt",
    "dec": "decrypt",
    "pu": "pack-upload",
    "pd": "pack-download",
    "au": "archive-upload",
    "ad": "archive-download",
    "su": "stream-upload",
    "sd": "stream-download",
    "dd": "dedup",
    "cl": "clone",
    "pi": "pack-inspect",
    "ae": "archive-extract",
    "rp": "repo",
    "sv": "serve",
    "lc": "lifecycle",
    "wt": "watch",
    "kg": "keygen",
    "bj": "backup-run",
    "bd": "backup-drill",
    "sch": "schedule",
    "ui": "webui",
    "encm": "envelope-encrypt",
    "decm": "envelope-decrypt",
}


COMMANDS = [
    "info",
    "download",
    "upload",
    "public",
    "delete",
    "doctor",
    "completion",
    "stop-tor",
    "job-status",
    "guest",
    "login",
    "register",
]


class Parser(argparse.ArgumentParser):
    """Argument parser that writes styled help and fails with `GofileError`."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `argparse` copies `formatter_class` onto the instance in its own __init__, so the
        # narrow-terminal formatter is injected instead of declared as a class attribute.
        kwargs.setdefault("formatter_class", GftHelpFormatter)
        super().__init__(*args, **kwargs)
        self._raw_tokens: list[str] = []

    @overload
    def parse_args(
        self, args: Optional[Iterable[str]] = None, namespace: None = None
    ) -> argparse.Namespace: ...

    @overload
    def parse_args(self, args: Optional[Iterable[str]], namespace: "_N") -> "_N": ...

    @overload
    def parse_args(self, *, namespace: "_N") -> "_N": ...

    def parse_args(self, args: Optional[Iterable[str]] = None, namespace: Any = None) -> Any:
        """Remember the raw tokens so `error` can suggest a mistyped command."""
        self._raw_tokens = list(sys.argv[1:] if args is None else args)
        return super().parse_args(args, namespace)

    def print_help(self, file: Optional[HelpStream] = None) -> None:
        """Write styled help to `file`, or to standard output when it is omitted."""
        from gofile_tool.cli.output import write_help

        write_help(self.format_help(), file or sys.stdout, no_color="--no-color" in sys.argv)

    def _command_hint(self, message: str) -> str:
        """Append a `gft COMMAND` suggestion when a short-flag cluster names a command.

        `-tui` is parsed as `-t ui`, so the duration error never shows the command the user
        meant; scanning the raw single-dash tokens recovers it without guessing on plain
        values like `gft -t bogus`.
        """
        if not message.startswith("argument -t/--timeout: Invalid duration"):
            return message
        from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
        from gofile_tool.cli.vocabulary import FRONTEND_NAMES

        known = set(COMMANDS) | set(EXTENDED_COMMANDS) | set(ALIASES) | set(FRONTEND_NAMES)
        for token in self._raw_tokens:
            if not token.startswith("-") or token.startswith("--") or len(token) < 3:
                continue
            candidate = token[1:]
            if candidate in known:
                canonical = ALIASES.get(candidate, candidate)
                return f"{message}; did you mean `gft {canonical}`?"
        return message

    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with `INVALID_INPUT` instead of exiting."""
        if message == "the following arguments are required: COMMAND":
            message = (
                "COMMAND is required; run `gft -h` for the full command list "
                "or `gft help COMMAND` for one command"
            )
        raise GofileError("INVALID_INPUT", self._command_hint(message))
