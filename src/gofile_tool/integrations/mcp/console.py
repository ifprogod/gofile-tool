"""Lightweight entrypoint for MCP console commands."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence

from gofile_tool import __version__


def main(argv: Sequence[str] | None = None) -> int:
    """Handle the version fast path before importing the MCP server launcher."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--version"]:
        try:
            sys.stdout.write(f"gft-mcp {__version__}\n")
            sys.stdout.flush()
        except BrokenPipeError:
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
            return 141
        return 0

    from .launcher import main as launcher_main

    return launcher_main(args)
