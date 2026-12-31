"""Reject options a command does not use, with one consistent message.

The shared parser stays flat; each command accepts only the options listed by `gft help COMMAND`.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from gofile_tool.cli.vocabulary import frontend_command
from gofile_tool.errors import GofileError

# Commands routed to their own parsers before the shared parser is built.
_FRONTENDS_WITHOUT_LANG = frozenset(
    {"check", "queue", "profile", "skill", "plugin", "commands", "examples"}
)
# `mcp` has its own parser as well, but it stays out of the `--lang` guard on purpose: that
# parser is argparse and already names the flag (`unrecognized arguments: --lang vi`).
_OWN_PARSER_COMMANDS = _FRONTENDS_WITHOUT_LANG | {"mcp"}


def _frontend_named_by_global_lang(argv: Sequence[str]) -> str:
    """Return the frontend command spelled after a leading global `--lang`, or `""`."""
    head = argv[0] if argv else ""
    if head.startswith("--lang="):
        return frontend_command(argv[1]) if len(argv) > 1 else ""
    if head == "--lang" and len(argv) > 2:
        return frontend_command(argv[2])
    return ""


def reject_frontend_lang(argv: Sequence[str]) -> None:
    """Reject `--lang` for the commands whose own parser would read its value as an action.

    Both spellings reach dispatch unconsumed: `gft check --lang vi` (after the command) and
    `gft --lang vi check` (the global position). The message names the flag so a reader does not
    have to guess which argument the parser choked on; the suggestion, not the message, carries
    the next step.
    """
    command = frontend_command(argv[0]) if argv else ""
    if command not in _FRONTENDS_WITHOUT_LANG:
        command = _frontend_named_by_global_lang(argv)
        if command not in _FRONTENDS_WITHOUT_LANG:
            return
    for arg in argv:
        if arg == "--":
            break
        if arg == "--lang" or arg.startswith("--lang="):
            raise GofileError(
                "INVALID_INPUT",
                f"gft {command} does not accept --lang.",
                suggestion=f"gft help {command}",
            )


def reject_unused_options(
    parser: argparse.ArgumentParser,
    argv: Sequence[str] | None,
    canonical: str,
) -> None:
    """Raise INVALID_INPUT when `argv` passes options the command never reads."""
    if canonical in _OWN_PARSER_COMMANDS:
        return
    from gofile_tool.cli.command_help import allowed_option_dests
    from gofile_tool.cli.parser import supplied_option_dests
    from gofile_tool.cli.stream_events import LONG_COMMANDS

    allowed = allowed_option_dests(canonical)
    if canonical in LONG_COMMANDS:
        # Long commands accept --stream-json even though the flag lives in the transfer block.
        allowed = allowed | {"stream_json"}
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
