"""Expansion of a profile invocation into plain CLI arguments."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from gofile_tool.cli.vocabulary import frontend_command
from gofile_tool.errors import GofileError

from .model import _invalid, _parser_for, default_path, load, profile_arguments


def _overridden_dests(parser: argparse.ArgumentParser, rest: list[str]) -> tuple[set[str], bool]:
    """Scan explicit CLI options; return overridden dests and whether a positional appeared."""
    overridden: set[str] = set()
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
    return overridden, positional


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
        profile_flag = any(
            arg in ("-p", "--profile") or arg.startswith(("-p=", "--profile=")) for arg in argv
        )
        if profile_flag:
            raise GofileError(
                "INVALID_INPUT",
                "-p/--profile: profile NAME required (see gft profile --help)",
            ) from None
        raise GofileError(
            "INVALID_INPUT",
            "--config is only valid with -p/--profile NAME (see gft profile --help)",
        ) from None
    try:
        profiles = load(settings.config)["profiles"]
    except FileNotFoundError as cause:
        raise GofileError(
            "INVALID_INPUT",
            f"Profile config not found: {settings.config}; run 'gft profile init' first",
        ) from cause
    if settings.profile not in profiles:
        available = ", ".join(sorted(profiles)) or "(none)"
        raise GofileError(
            "NOT_FOUND",
            f"Unknown profile {settings.profile!r}; available: {available}",
        ) from None
    command, target, arguments = profile_arguments(profiles[settings.profile])
    from gofile_tool.cli.parser import ALIASES

    canonical = frontend_command(ALIASES.get(command, command))
    if rest and not rest[0].startswith("-"):
        if frontend_command(ALIASES.get(rest[0], rest[0])) != canonical:
            raise _invalid()
        rest = rest[1:]
    parser = _parser_for(command)
    overridden, positional = _overridden_dests(parser, rest)
    prefix = [canonical]
    if target is not None and not positional:
        prefix.append(target)
    for dest, values in arguments:
        if dest not in overridden:
            prefix.extend(values)
    return prefix + rest
