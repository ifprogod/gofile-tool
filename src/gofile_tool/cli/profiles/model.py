"""Profile file bounds, forbidden keys, loading, and argument declarations."""

import argparse
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from gofile_tool.cli.vocabulary import frontend_command
from gofile_tool.errors import GofileError

MAX_CONFIG = 16 * 1024 * 1024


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
    """Return the default profile configuration path.

    Honors ``XDG_CONFIG_HOME`` when it is set to an absolute path (XDG Base
    Directory spec); otherwise falls back to ``~/.config``.
    """
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "gofile-tool" / "profiles.json"


def load(path: Path) -> dict[str, Any]:
    """Load and validate a bounded, private profile configuration file."""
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


def _profile_option_tokens(
    parser: argparse.ArgumentParser, options: dict[str, Any]
) -> list[tuple[str, list[str]]]:
    """Validate one profile's option map against its command parser."""
    arguments: list[tuple[str, list[str]]] = []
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
    return arguments


def _parse_profile_command(
    parser: argparse.ArgumentParser,
    command: str,
    target: Optional[str],
    arguments: list[tuple[str, list[str]]],
) -> None:
    """Replay the profile through the real parser; any rejection is `_invalid()`."""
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


def profile_arguments(profile: Any) -> tuple[str, Optional[str], list[tuple[str, list[str]]]]:
    """Validate one profile and return its command, target, and option tokens."""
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
    arguments = _profile_option_tokens(parser, options)
    _parse_profile_command(parser, command, target, arguments)
    return command, target, arguments
