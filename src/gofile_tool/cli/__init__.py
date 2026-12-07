"""Expose stable GFT CLI imports and a supervised console entrypoint."""

import os
import sys
from typing import TYPE_CHECKING, NoReturn

from gofile_tool.cli.parser import build_parser
from gofile_tool.cli.supervisor import entrypoint as supervised_entrypoint

__all__ = ["build_parser", "entrypoint", "main", "save_token"]

if TYPE_CHECKING:
    from gofile_tool.cli.engine import main as main
    from gofile_tool.cli.engine import save_token as save_token


def __getattr__(name: str) -> object:
    if name in ("main", "save_token"):
        from gofile_tool.cli import engine

        value = getattr(engine, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def entrypoint() -> NoReturn:
    """Handle consumer cancellation, including argparse help/version output."""
    try:
        try:
            supervised_entrypoint()
        finally:
            # Flush before interpreter shutdown to handle EPIPE here instead of printing it as
            # an unraisable error with exit status 120.
            sys.stdout.flush()
    except BrokenPipeError:
        # Prevent a second failed flush during shutdown. Leave SIGPIPE's process-wide disposition
        # unchanged in applications that import this package.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        raise SystemExit(141) from None
