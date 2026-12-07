"""Reject options a command does not use, with one consistent message.

The shared parser stays flat for compatibility, but each command now accepts only
the vocabulary documented by `gft help COMMAND`.
"""

from __future__ import annotations

import argparse
from typing import Optional, Sequence

from gofile_tool.errors import GofileError

# Commands routed to their own parsers before the shared parser is built.
_OWN_PARSER_COMMANDS = frozenset({"check", "queue", "profile", "skill", "commands", "examples"})


def reject_unused_options(
    parser: argparse.ArgumentParser,
    argv: Optional[Sequence[str]],
    canonical: str,
) -> None:
    """Raise INVALID_INPUT when `argv` passes options the command never reads."""
    if canonical in _OWN_PARSER_COMMANDS:
        return
    from gofile_tool.cli.command_help import allowed_option_dests
    from gofile_tool.cli.parser import supplied_option_dests

    allowed = allowed_option_dests(canonical)
    unused = supplied_option_dests(parser, argv) - allowed - {"help", "version"}
    if not unused:
        return
    flags = [
        "/".join(action.option_strings)
        for action in parser._actions
        if action.dest in unused and action.option_strings
    ]
    raise GofileError(
        "INVALID_INPUT",
        f"Option(s) not used by 'gft {canonical}': {', '.join(flags)}. "
        f"Run 'gft help {canonical}' for its options.",
    )
