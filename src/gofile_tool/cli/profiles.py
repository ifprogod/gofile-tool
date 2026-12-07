"""Bounded, declarative CLI profiles. Never execute configuration as code."""

import argparse
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Optional, Sequence
from urllib.parse import urlsplit

from gofile_tool.cli.output import emit, empty_envelope
from gofile_tool.cli.vocabulary import FRONTEND_NAMES, FrontendParser, frontend_command
from gofile_tool.errors import GofileError

MAX_CONFIG = 16 * 1024 * 1024
# Consent and secret material must always come from the current invocation.
FORBIDDEN = {
    "token",
    "token-pool",
    "password",
    "value",
    "execute",
    "yes",
    "force",
    "apply",
    "overwrite",
    "token-stdin",
    "help",
    "version",
    "export-token",
    "browser-no-sandbox",
}


def _invalid() -> GofileError:
    return GofileError("INVALID_INPUT", "Invalid profile configuration; use gft profile --help")


def default_path() -> Path:
    return Path.home() / ".config/gofile-tool/profiles.json"


def load(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise _invalid()
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _invalid()
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_CONFIG + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_CONFIG:
        raise _invalid()
    try:
        content = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise _invalid() from None
    if (
        not isinstance(content, dict)
        or set(content) != {"version", "profiles"}
        or type(content["version"]) is not int
        or content["version"] != 1
        or not isinstance(content["profiles"], dict)
    ):
        raise _invalid()
    for name, profile in content["profiles"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise _invalid()
        profile_arguments(profile)
    return content


def _parser_for(command: str) -> argparse.ArgumentParser:
    from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED
    from gofile_tool.cli.parser import ALIASES, COMMANDS, build_parser

    canonical = frontend_command(ALIASES.get(command, command))
    if canonical == "check":
        from gofile_tool.jobs.temp_downloads import _parser

        return _parser()
    if canonical not in COMMANDS + EXTENDED:
        raise _invalid()
    return build_parser()


def profile_arguments(profile: Any) -> tuple[str, Optional[str], list[tuple[str, list[str]]]]:
    if (
        not isinstance(profile, dict)
        or not {"command", "options"} <= set(profile)
        or set(profile) - {"command", "options", "target"}
    ):
        raise _invalid()
    command, target, options = profile["command"], profile.get("target"), profile["options"]
    if (
        not isinstance(command, str)
        or not isinstance(options, dict)
        or (
            target is not None
            and (not isinstance(target, str) or not target or target.startswith("-"))
        )
    ):
        raise _invalid()
    parser = _parser_for(command)
    arguments = []
    for key, value in options.items():
        if key in FORBIDDEN or not re.fullmatch(r"[a-z][a-z0-9-]*", key):
            raise _invalid()
        action = parser._option_string_actions.get("--" + key)
        if action is None or value is None or isinstance(value, (dict, list)):
            raise _invalid()
        if action.nargs == 0:
            if not isinstance(value, bool):
                raise _invalid()
            args = ["--" + key] if value else []
        else:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise _invalid()
            text = str(value)
            if callable(action.type):
                try:
                    action.type(text)
                except (ValueError, TypeError, argparse.ArgumentTypeError):
                    raise _invalid() from None
            if action.choices is not None and value not in action.choices:
                raise _invalid()
            if key == "proxy" and (urlsplit(text).username or urlsplit(text).password):
                raise _invalid()
            args = ["--" + key + "=" + text]
        arguments.append((action.dest, args))
    from gofile_tool.cli.parser import ALIASES

    canonical = frontend_command(ALIASES.get(command, command))
    flat = [value for _, values in arguments for value in values]
    try:
        parsed = parser.parse_args(
            ([canonical] if canonical != "check" else []) + [target or "PROFILE_TARGET"] + flat
        )
        if canonical == "check":
            from gofile_tool.jobs.temp_downloads import _validate

            _validate(parsed)
    except GofileError:
        raise _invalid() from None
    return command, target, arguments


def expand(argv: Sequence[str]) -> list[str]:
    """Explicit CLI options replace profile options, including mutually exclusive pairs."""
    if argv and frontend_command(argv[0]) == "profile":
        return list(argv)
    if not any(
        arg in ("-p", "--profile", "--config")
        or (arg.startswith("-p") and not arg.startswith("--"))
        or arg.startswith(("--profile=", "--config="))
        for arg in argv
    ):
        return list(argv)
    bootstrap = argparse.ArgumentParser(add_help=False, exit_on_error=False)
    bootstrap.add_argument("-p", "--profile")
    bootstrap.add_argument("--config", type=Path, default=default_path())
    try:
        settings, rest = bootstrap.parse_known_args(argv)
    except argparse.ArgumentError:
        raise _invalid() from None
    if not settings.profile:
        raise _invalid()
    profiles = load(settings.config)["profiles"]
    if settings.profile not in profiles:
        raise _invalid()
    command, target, arguments = profile_arguments(profiles[settings.profile])
    from gofile_tool.cli.parser import ALIASES

    canonical = frontend_command(ALIASES.get(command, command))
    if rest and not rest[0].startswith("-"):
        if frontend_command(ALIASES.get(rest[0], rest[0])) != canonical:
            raise _invalid()
        rest = rest[1:]
    parser = _parser_for(command)
    overridden = set()
    positional = False
    skip = False
    for item in rest:
        if skip:
            skip = False
            continue
        option = item.split("=", 1)[0]
        action = parser._option_string_actions.get(option)
        attached = False
        if action is None and len(option) > 2 and not option.startswith("--"):
            action = parser._option_string_actions.get(option[:2])
            attached = action is not None
        if action:
            overridden.add(action.dest)
            skip = action.nargs != 0 and "=" not in item and not attached
            for group in parser._mutually_exclusive_groups:
                if action in group._group_actions:
                    overridden.update(member.dest for member in group._group_actions)
        elif not item.startswith("-"):
            positional = True
    prefix = [canonical]
    if target is not None and not positional:
        prefix.append(target)
    for dest, values in arguments:
        if dest not in overridden:
            prefix.extend(values)
    return prefix + rest


def profile_parser() -> argparse.ArgumentParser:
    parser = FrontendParser(
        prog="gft profile",
        description="Local JSON profiles; CLI flags override options. No inline credentials or saved execution consent.",
        epilog="Usage: gft profile init; edit the JSON; gft ck -p weekly -x. Config: ~/.config/gofile-tool/profiles.json",
    )
    parser.add_argument("action", choices=("init", "list", "show", "validate", "path", "resolve"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("--config", type=Path, default=default_path())
    parser.add_argument("--format", choices=("auto", "json", "plain", "rich"), default="auto")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    return parser


def profile_main(argv: Sequence[str]) -> int:
    args = profile_parser().parse_args(argv)
    envelope = empty_envelope()
    envelope["command"] = "profile"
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
                "fast": {"command": "download", "options": {"workers": 8, "limit-rate": "10MiB/s"}},
            },
        }
        fd = os.open(args.config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(content, stream, indent=2)
            stream.write("\n")
        data = {"created": str(args.config)}
    else:
        content = load(args.config)
        data = {"profiles": sorted(content["profiles"])}
        if args.action in ("show", "resolve"):
            if args.name not in content["profiles"]:
                raise _invalid()
            data = content["profiles"][args.name]
            if args.action == "resolve":
                command, target, arguments = profile_arguments(data)
                data = dict(
                    command=command,
                    target=target,
                    options=[value for _, values in arguments for value in values],
                    execution_consent_saved=False,
                    network_access=False,
                )
    envelope.update(ok=True, data=data)
    from gofile_tool.cli.output import output_mode
    from gofile_tool.cli.presentation import display_options

    emit(envelope, output_mode(args), args.no_color, **display_options(args))
    return 0


def dispatch(argv: Sequence[str]) -> Optional[int]:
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
    if len(argv) == 2 and argv[0] == "help" and argv[1] in FRONTEND_NAMES:
        return dispatch([argv[1], "--help"])
    return None
