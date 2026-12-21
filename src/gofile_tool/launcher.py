"""Lightweight console launcher with a fast path for version checks."""

from __future__ import annotations

import os
import sys
from typing import NoReturn

from gofile_tool import __version__


def entrypoint() -> NoReturn:
    """Print the package version without importing the full CLI command graph."""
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
