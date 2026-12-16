"""Command and alias tables plus the parser result type."""

import argparse
import sys
from typing import NoReturn, Optional

from gofile_tool.cli.output import HelpStream
from gofile_tool.errors import GofileError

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

    def print_help(self, file: Optional[HelpStream] = None) -> None:
        """Write styled help to `file`, or to standard output when it is omitted."""
        from gofile_tool.cli.output import write_help

        write_help(self.format_help(), file or sys.stdout, no_color="--no-color" in sys.argv)

    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with `INVALID_INPUT` instead of exiting."""
        raise GofileError("INVALID_INPUT", message)
