"""Discover commands and runnable examples without credentials or network."""

import argparse
from collections.abc import Sequence

from gofile_tool.cli.command_help import _help_example
from gofile_tool.cli.output import emit, empty_envelope, output_mode
from gofile_tool.cli.parser import ALIASES
from gofile_tool.cli.presentation import add_display_arguments, display_options
from gofile_tool.cli.vocabulary import FrontendParser
from gofile_tool.errors import GofileError

GROUPS = {
    "transfer": (
        "download",
        "upload",
        "sync",
        "watch",
        "repo",
        "pack-upload",
        "pack-download",
        "pack-heal",
        "archive-upload",
        "archive-download",
        "archive-extract",
        "stream-upload",
        "stream-download",
        "git-lfs",
        "batch",
        "queue",
        "check",
    ),
    "inspect": ("info", "tree", "links", "pack-inspect", "verify", "quota", "tui"),
    "account": ("guest", "login", "register", "account", "servers", "reset-token"),
    "manage": (
        "mkdir",
        "rename",
        "set",
        "copy",
        "clone",
        "move",
        "import",
        "search",
        "dedup",
        "lifecycle",
        "public",
        "delete",
        "restore",
        "empty-recycle",
    ),
    "links": ("direct-link", "update-link", "delete-link", "serve"),
    "crypto": ("encrypt", "decrypt", "keygen", "sign", "verify-sig"),
    "local": (
        "doctor",
        "job-status",
        "job-reconcile",
        "clean-locks",
        "history",
        "webui",
        "cleanup",
        "skill",
        "schema",
        "completion",
        "profile",
        "plugin",
        "commands",
        "examples",
        "version",
        "env",
        "support-bundle",
        "mcp",
        "link-info",
        "update-check",
        "state",
    ),
    "legacy": ("stop-tor",),
}
EXAMPLES = {
    "check": "gft ck links.txt",
    "queue": "gft queue list --queue-dir ./queue",
    "profile": "gft profile list",
    "skill": "gft skill check",
    "plugin": "gft plugin install ./my_plugin.py",
    "commands": "gft commands --group transfer",
    "examples": "gft examples download",
}


def catalog_parser(command: str) -> argparse.ArgumentParser:
    """Build the offline discovery parser for `commands` or `examples`."""
    parser = FrontendParser(
        prog="gft " + command,
        description="Offline command discovery; examples are not executed.",
        epilog=(
            "Example: gft commands --group transfer --json"
            if command == "commands"
            else "Example: gft examples --search download"
        ),
    )
    parser.add_argument("command", nargs="?", help="optional canonical command or alias")
    parser.add_argument("--group", choices=tuple(GROUPS), help="filter by command group")
    parser.add_argument("--search", default="", help="case-insensitive command/example substring")
    parser.add_argument(
        "--count", action="store_true", help="print how many matching commands exist and exit"
    )
    parser.add_argument(
        "--format",
        choices=("auto", "json", "plain", "rich"),
        default="auto",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    add_display_arguments(parser)
    return parser


def catalog_main(command: str, argv: Sequence[str]) -> int:
    """Print matching commands or examples and return the process exit code."""
    args = catalog_parser(command).parse_args(argv)
    aliases = {
        **ALIASES,
        "ck": "check",
        "q": "queue",
        "pf": "profile",
        "config": "profile",
        "profiles": "profile",
        "sk": "skill",
    }
    selected = aliases.get(args.command, args.command)
    names = {name for group in GROUPS.values() for name in group}
    if selected and selected not in names:
        raise GofileError("INVALID_INPUT", "Unknown command; use gft commands")
    rows = []
    for group, commands in GROUPS.items():
        for name in commands:
            example = EXAMPLES.get(name) or _help_example(name)
            if (args.group and args.group != group) or (selected and selected != name):
                continue
            if args.search.casefold() not in (name + " " + example).casefold():
                continue
            rows.append(
                {
                    "command": name,
                    "group": group,
                    "aliases": sorted(key for key, value in aliases.items() if value == name),
                    "example": example,
                }
            )
    envelope = empty_envelope()
    if args.count:
        envelope.update(
            ok=True, command=command, data={"count": len(rows), "network_access": False}
        )
    else:
        envelope.update(ok=True, command=command, data={"commands": rows, "network_access": False})
    emit(envelope, output_mode(args), args.no_color, **display_options(args))
    return 0
