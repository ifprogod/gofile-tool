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


def _mute_stdout() -> None:
    """Point stdout at devnull so the interpreter's final flush cannot fail a second time."""
    try:
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
    except (OSError, ValueError):
        pass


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
        _mute_stdout()
        raise SystemExit(141) from None
    except OSError as exc:
        # A full disk, an unreadable device or a closed descriptor is a write failure, not an
        # internal error: report it on stderr and exit 6 instead of letting the interpreter's
        # shutdown flush print a traceback and exit 120.
        _mute_stdout()
        try:
            sys.stderr.write(f"gft: cannot write output: {exc.strerror or exc}\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        raise SystemExit(6) from None
