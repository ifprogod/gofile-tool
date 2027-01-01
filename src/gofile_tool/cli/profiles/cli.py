"""Profile subcommand parser, entry point, and dispatch."""

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Optional

from gofile_tool.cli.option_policy import reject_frontend_lang
from gofile_tool.cli.output import emit, empty_envelope
from gofile_tool.cli.vocabulary import FRONTEND_NAMES, FrontendParser, frontend_command
from gofile_tool.errors import GofileError

from .model import default_path, load, profile_arguments


def profile_parser() -> argparse.ArgumentParser:
    """Build the `gft profile` parser for local JSON profiles."""
    parser = FrontendParser(
        prog="gft profile",
        description="Local JSON profiles; CLI flags override options. No inline credentials or saved execution consent.",
        epilog=(
            "Usage: gft profile init; edit the JSON; gft ck -p weekly -x. "
            "Config: ~/.config/gofile-tool/profiles.json "
            "(or $XDG_CONFIG_HOME/gofile-tool/profiles.json when set)\n"
            "Example: gft profile init --json"
        ),
    )
    parser.add_argument(
        "action",
        choices=("init", "list", "show", "validate", "path", "resolve"),
        help="profile operation to run",
    )
    parser.add_argument("name", nargs="?", help="profile name used by show and resolve")
    parser.add_argument(
        "--config", type=Path, default=default_path(), help="profiles JSON file to read or write"
    )
    parser.add_argument(
        "--format",
        choices=("auto", "json", "plain", "rich"),
        default="auto",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    return parser


def profile_main(argv: Sequence[str]) -> int:
    """Run one profile action, print its envelope, and return the exit code."""
    args = profile_parser().parse_args(argv)
    envelope = empty_envelope()
    envelope["command"] = "profile"
    exit_code = 0
    try:
        if args.action == "path":
            data: Any = {"path": str(args.config.absolute()), "exists": args.config.exists()}
        elif args.action == "init":
            args.config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            content: dict[str, Any] = {
                "version": 1,
                "profiles": {
                    "weekly": {
                        "command": "check",
                        "target": "links.txt",
                        "options": {"unlimited": True, "jobs": 1, "workers": 4},
                    },
                    "fast": {
                        "command": "download",
                        "options": {"workers": 8, "limit-rate": "10MiB/s"},
                    },
                },
            }
            fd = os.open(args.config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(content, stream, indent=2)
                stream.write("\n")
            data = {"created": str(args.config)}
        else:
            try:
                content = load(args.config)
            except FileNotFoundError as cause:
                if args.action in ("list", "validate"):
                    data = {"profiles": []}
                    envelope["warnings"] = ["No profiles yet; run 'gft profile init' to create one"]
                else:
                    raise GofileError(
                        "INVALID_INPUT",
                        f"Profile config not found: {args.config}; run 'gft profile init' first",
                    ) from cause
            else:
                data = {"profiles": sorted(content["profiles"])}
                if args.action in ("show", "resolve"):
                    available = ", ".join(sorted(content["profiles"])) or "(none)"
                    if args.name is None:
                        raise GofileError(
                            "INVALID_INPUT",
                            f"Profile name required; available: {available}",
                        )
                    if args.name not in content["profiles"]:
                        raise GofileError(
                            "NOT_FOUND",
                            f"Unknown profile {args.name!r}; available: {available}",
                        )
                    data = content["profiles"][args.name]
                if args.action == "resolve":
                    command, target, arguments = profile_arguments(data)
                    data = {
                        "command": command,
                        "target": target,
                        "options": [value for _, values in arguments for value in values],
                        "execution_consent_saved": False,
                        "network_access": False,
                    }
        envelope.update(ok=True, data=data)
    except Exception as cause:
        from gofile_tool.cli.engine.runner import _map_exception

        error = _map_exception(cause)
        envelope["error"] = error.as_dict()
        exit_code = error.exit_code
    from gofile_tool.cli.output import output_mode
    from gofile_tool.cli.presentation import display_options

    emit(envelope, output_mode(args), args.no_color, **display_options(args))
    return exit_code


def dispatch(argv: Sequence[str]) -> Optional[int]:
    """Run a frontend command and return its exit code, or `None` when `gft` handles it."""
    if len(argv) > 1 and argv[0] == "--json" and frontend_command(argv[1]):
        # `gft --json queue list …` is a natural spelling of the global flag; frontend
        # parsers accept it after the command name, so move it there.
        return dispatch([argv[1], "--json", *argv[2:]])
    reject_frontend_lang(argv)
    if argv and argv[0] in ("commands", "examples"):
        from gofile_tool.cli.catalog import catalog_main

        return catalog_main(argv[0], argv[1:])
    if argv and frontend_command(argv[0]) == "check":
        from gofile_tool.jobs.temp_downloads import main

        return main(argv[1:])
    if argv and frontend_command(argv[0]) == "queue":
        from gofile_tool.jobs.download_queue import main as queue_main

        return queue_main(argv[1:])
    if argv and frontend_command(argv[0]) == "profile":
        return profile_main(argv[1:])
    if argv and frontend_command(argv[0]) == "skill":
        from gofile_tool.cli.skill_cli import skill_main

        return skill_main(argv[1:])
    if argv and frontend_command(argv[0]) == "mcp":
        from gofile_tool.cli.mcp_cli import mcp_main

        return mcp_main(argv[1:])
    if argv and frontend_command(argv[0]) == "state":
        from gofile_tool.cli.local_state import state_main

        return state_main(argv[1:])
    if argv and frontend_command(argv[0]) == "plugin":
        from gofile_tool.plugins.cli import main as plugin_main

        return plugin_main(argv[1:])
    if len(argv) == 2 and argv[0] == "help" and argv[1] in FRONTEND_NAMES:
        return dispatch([argv[1], "--help"])
    return None
