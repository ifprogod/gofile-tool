"""Lightweight console launcher with a fast path for version checks."""

from __future__ import annotations

import os
import sys
from typing import NoReturn

from gofile_tool import __version__


def _tolerate_unencodable_output() -> None:
    """Never let the console encoding turn help text into a traceback.

    `gft --help` prints `·` and the Vietnamese help prints accented text. A POSIX locale or an
    ASCII `PYTHONIOENCODING` — the default on a bare Termux or a `LC_ALL=C` container — used to
    raise `UnicodeEncodeError` before a single line of help was written. Substituting escapes
    keeps the text readable and the exit status honest.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="backslashreplace")
        except (OSError, ValueError):
            continue


def entrypoint() -> NoReturn:
    """Print the package version without importing the full CLI command graph."""
    _tolerate_unencodable_output()
    argv = sys.argv[1:]
    if argv in (["--version"], ["-V"], ["-v"]):
        try:
            sys.stdout.write(f"gft {__version__}\n")
            sys.stdout.flush()
        except BrokenPipeError:
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
            raise SystemExit(141) from None
        raise SystemExit(0)

    from gofile_tool.cli import entrypoint as cli_entrypoint

    cli_entrypoint()
