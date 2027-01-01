"""Parser assembly, deadline wiring, and option introspection."""

import argparse
import sys
from collections.abc import Sequence
from typing import Optional

from gofile_tool import __version__
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.vocabulary import FRONTEND_NAMES
from gofile_tool.errors import GofileError

from .options import (
    _add_authentication_arguments,
    _add_limit_arguments,
    _add_management_arguments,
    _add_output_arguments,
)
from .spec import ALIASES, COMMANDS, Parser
from .transfer import _add_transfer_arguments


def configure_deadline(args: argparse.Namespace) -> None:
    """Keep metadata commands bounded; allow large transfers more time by default."""
    if args.deadline is None:
        command = ALIASES.get(args.cmd, args.cmd)
        args.deadline = (
            7200
            if command
            in (
                "upload",
                "download",
                "batch",
                "sync",
                "pack-upload",
                "pack-download",
                "pack-heal",
                "archive-upload",
                "archive-download",
                "stream-upload",
                "stream-download",
                "repo",
                "serve",
                "watch",
                "backup-run",
                "backup-drill",
                "schedule",
                "webui",
            )
            else 300
        )


def build_parser() -> Parser:
    """Build the complete `gft` argument parser from the command specifications."""
    parser = Parser(
        prog="gft",
        usage="gft COMMAND [TARGET] [OPTIONS]",
        description=(
            "Gofile file transfers and content management\n\n"
            "COMMANDS\n"
            "  Transfer    download (dl, d) · upload (up, u) · sync · watch (wt) · repo (rp)\n"
            "              pack-upload (pu) · pack-download (pd) · pack-heal · archive-upload (au)\n"
            "              archive-download (ad) · archive-extract (ae) · stream-upload (su)\n"
            "              stream-download (sd) · git-lfs · batch · queue (q) · check (ck)\n"
            "  Inspect     info (i, ls) · tree · links · pack-inspect (pi) · verify · quota · tui\n"
            "  Account     guest · login · register · account · servers · reset-token\n"
            "  Manage      mkdir · rename · set · copy · clone (cl) · move · import · search\n"
            "              dedup (dd) · lifecycle (lc) · public · delete (rm) · restore · empty-recycle\n"
            "  Links       direct-link · update-link · delete-link · serve (sv)\n"
            "  Crypto      encrypt (enc) · decrypt (dec) · keygen (kg) · sign · verify-sig\n"
            "              envelope-encrypt (encm) · envelope-decrypt (decm)\n"
            "  Backup      backup-run (bj) · backup-drill (bd) · schedule (sch) · schedule-recipe\n"
            "  Platform    plugin-list · controlplane-user-add · audit-verify · webui (ui)\n"
            "  Local       daemon (run|status) · doctor · job-status · job-reconcile (reconcile) · clean-locks\n"
            "              · cleanup · history · state · skill (sk) · schema · completion · profile · commands\n"
            "              · examples · version · env · support-bundle · mcp · link-info\n"
            "              · update-check\n"
            "  Legacy      stop-tor (removed; reports an error)\n\n"
        ),
        epilog=(
            "QUICK START\n"
            "  gft doctor --local             Offline readiness checks\n"
            "  gft dl CODE -o downloads       Download authorized content\n"
            "  gft upload ./photos --recursive --dry-run --json\n\n"
            "PROFILES\n"
            "  gft profile init               Create editable JSON profiles\n"
            "  gft ck -p weekly -x            Run saved checks with explicit consent\n"
            "  -p NAME / --config FILE        Profile options, CLI flags win\n\n"
            "HELP & OUTPUT\n"
            "  gft help COMMAND               Focused flags and examples\n"
            "  --format rich|plain|json        Choose presentation\n"
            "  --json                         Full machine-readable results\n"
            "  --no-color / NO_COLOR           Disable color\n\n"
            "Executables: gft, gofile-tool, gf · MCP: gft-mcp"
        ),
    )
    parser.add_argument("-v", "-V", "--version", action="version", version="gft " + __version__)
    parser.add_argument(
        "cmd",
        metavar="COMMAND",
        # `register` is named both in the core list and by `*OPERATIONS`; a repeated choice would
        # print twice in the usage line and in shell completion, so the union keeps one entry each.
        choices=list(dict.fromkeys([*COMMANDS, *EXTENDED_COMMANDS, *ALIASES, *FRONTEND_NAMES])),
        help="operation; see command groups above",
    )
    parser.add_argument(
        "target", metavar="TARGET", nargs="?", help="content ID, path or command target"
    )
    _add_transfer_arguments(parser)
    _add_management_arguments(parser)
    _add_authentication_arguments(parser)
    _add_limit_arguments(parser)
    policy = parser.add_argument_group("policy")
    policy.add_argument(
        "--policy",
        metavar="FILE",
        help="guardrail policy TOML (default: $XDG_CONFIG_HOME/gofile-tool/gft.policy.toml, then ./gft.policy.toml)",
    )
    _add_output_arguments(parser)
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    return parser


def supplied_option_dests(
    parser: argparse.ArgumentParser, argv: Optional[Sequence[str]]
) -> set[str]:
    """Return the dests of options explicitly present in `argv`; defaults cannot be rejected as
    unused.
    """
    tokens = list(sys.argv[1:] if argv is None else argv)
    by_flag: dict[str, argparse.Action] = {}
    for action in parser._actions:
        for flag in action.option_strings:
            by_flag[flag] = action
    supplied: set[str] = set()
    index = 0
    while index < len(tokens):
        arg = tokens[index]
        index += 1
        if arg == "--":
            break
        if not arg.startswith("-") or arg == "-":
            continue
        flag, equals, _value = arg.partition("=")
        found = by_flag.get(flag)
        if found is None:
            continue
        supplied.add(found.dest)
        if equals or found.nargs in (0, argparse.SUPPRESS):
            continue
        if found.nargs in (None, 1):
            index += 1
        elif found.nargs == "?":
            if index < len(tokens) and not tokens[index].startswith("-"):
                index += 1
        else:
            while index < len(tokens) and not tokens[index].startswith("-"):
                index += 1
    return supplied


def command_help_text(command: str) -> str:
    """Return focused help while preserving the parser module's import contract."""
    from gofile_tool.cli.command_help import command_help_text as render_command_help

    return render_command_help(command)


def _help_example(command: str) -> str:
    """Return the standard example for a command."""
    from gofile_tool.cli.command_help import _help_example as command_example

    return command_example(command)


def _option_strings() -> tuple[set[str], set[str]]:
    """Return the global option strings, split into the ones that take a value and the flags."""
    value_options: set[str] = set()
    flag_options: set[str] = set()
    for action in build_parser()._actions:
        if not action.option_strings:
            continue
        if action.nargs == 0:
            flag_options.update(action.option_strings)
        else:
            value_options.update(action.option_strings)
    return value_options, flag_options


def _leading_positional_index(argv: list[str]) -> int:
    """Return the index of the first token that is not a leading global option.

    Global options may precede the command (`gft --json info CODE`, `gft -p weekly ck -x`) and an
    option that takes a value hides its value from this scan. Without this, `help` was only
    recognized as the very first token, so `gft --lang vi help check` failed as an unknown COMMAND
    choice instead of printing the page.
    """
    value_options, _ = _option_strings()
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument in value_options:
            index += 2
            continue
        if any(argument.startswith(option + "=") for option in value_options):
            index += 1
            continue
        if argument.startswith("-") and argument != "-":
            index += 1
            continue
        break
    return min(index, len(argv))


def _positionals(argv: list[str], start: int) -> list[str]:
    """Return the non-option tokens of `argv[start:]`, so `gft help --lang vi ck` reads as help."""
    value_options, flag_options = _option_strings()
    positionals: list[str] = []
    index = start
    while index < len(argv):
        argument = argv[index]
        if argument in value_options:
            index += 2
            continue
        if argument in flag_options or any(argument.startswith(o + "=") for o in value_options):
            index += 1
            continue
        # Anything else - a command name or an option this parser does not know - is a candidate
        # command, so `gft help --bogus check` reports the two-token mistake instead of guessing.
        positionals.append(argument)
        index += 1
    return positionals


def help_text_for_argv(argv: list[str]) -> Optional[str]:
    """Recognize `gft help COMMAND` and `gft COMMAND --help` before global parsing."""
    commands = set(COMMANDS + EXTENDED_COMMANDS + list(ALIASES))
    tokens = list(argv)
    argv = tokens[_leading_positional_index(tokens) :]
    if argv and argv[0] == "help":
        requested = _positionals(
            tokens, tokens.index("help", _leading_positional_index(tokens)) + 1
        )
        if not requested:
            return build_parser().format_help()
        if len(requested) != 1:
            raise GofileError("INVALID_INPUT", "Use `gft help COMMAND` with exactly one command")
        return command_help_text(requested[0])
    if argv and argv[0] in commands and any(arg in ("-h", "--help") for arg in argv[1:]):
        return command_help_text(argv[0])
    return None
