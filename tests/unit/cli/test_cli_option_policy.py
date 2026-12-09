"""Regression tests: the option policy matches the per-command help.

Every command now accepts only the command-specific options documented by
`gft help COMMAND`; credential, routing, timeout and output options stay global.
"""

from __future__ import annotations

import argparse
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.cli import engine
from gofile_tool.cli.command_help import (
    GLOBAL_OPTION_DESTS,
    allowed_option_dests,
    command_help_text,
    semantic_option_dests,
)
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.parser import ALIASES, COMMANDS, build_parser, supplied_option_dests
from gofile_tool.errors import GofileError

OWN_PARSER_COMMANDS = {"check", "queue", "profile", "skill", "commands", "examples"}
ALL_COMMANDS = sorted(set(COMMANDS + EXTENDED_COMMANDS) - OWN_PARSER_COMMANDS)


def _parser_dests() -> set[str]:
    return {action.dest for action in build_parser()._actions}


def test_global_options_are_credential_routing_limit_and_output_only() -> None:
    assert GLOBAL_OPTION_DESTS == {
        "json",
        "format",
        "no_color",
        "lang",
        "webhook_url",
        "webhook_secret_env",
        "theme",
        "width",
        "rows",
        "compact",
        "token_file",
        "token_pool",
        "token_keyring",
        "token_stdin",
        "proxy",
        "auth_mode",
        "password_env",
        "export_token",
        "force",
        "browser_no_sandbox",
        "no_tor",
        "timeout",
        "deadline",
        "retries",
        "retry_guest",
        "adaptive_rate",
    }
    assert GLOBAL_OPTION_DESTS <= _parser_dests()


@pytest.mark.parametrize("command", ALL_COMMANDS)
def test_every_command_vocabulary_is_real_and_documented(command: str) -> None:
    semantic = semantic_option_dests(command)
    assert semantic <= _parser_dests()
    assert not semantic & GLOBAL_OPTION_DESTS
    assert allowed_option_dests(command) == GLOBAL_OPTION_DESTS | semantic
    help_text = command_help_text(command)
    for action in build_parser()._actions:
        if action.dest in semantic and action.option_strings:
            assert action.option_strings[0] in help_text, (command, action.dest)
    assert "Shared by every command" in help_text


def test_every_semantic_option_is_accepted_somewhere() -> None:
    covered: set[str] = set()
    for command in ALL_COMMANDS:
        covered |= semantic_option_dests(command)
    expected = _parser_dests() - GLOBAL_OPTION_DESTS - {"help", "version", "cmd", "target"}
    assert expected - covered == set()


def test_strict_only_for_network_commands() -> None:
    assert "strict" in semantic_option_dests("tree")
    assert "strict" in semantic_option_dests("download")
    assert "strict" not in semantic_option_dests("schema")
    assert "strict" not in semantic_option_dests("keygen")


def test_supplied_option_dests_scans_argv() -> None:
    parser = build_parser()
    argv = [
        "tree",
        "abc",
        "--include=*.txt",
        "-o",
        "out",
        "--json",
        "--max-files",
        "5",
        "--query",
        "-x",
        "--unknown",
        "--",
        "--sha256",
    ]
    assert supplied_option_dests(parser, argv) == {"include", "out", "json", "max_files", "query"}
    assert supplied_option_dests(parser, []) == set()
    assert supplied_option_dests(parser, ["-"]) == set()


def test_supplied_option_dests_uses_sys_argv_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gft", "info", "abc", "--page-size", "10"])
    assert supplied_option_dests(build_parser(), None) == {"page_size"}


def test_supplied_option_dests_handles_every_nargs_shape() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", nargs="?")
    parser.add_argument("--flag", action="store_true")
    parser.add_argument("--one", nargs=1)
    parser.add_argument("--maybe", nargs="?")
    parser.add_argument("--many", nargs="*")
    parser.add_argument("--plus", nargs="+")
    parser.add_argument("--suppressed", nargs=argparse.SUPPRESS)
    argv = [
        "--flag",
        "--one",
        "x",
        "--maybe",
        "--many",
        "a",
        "b",
        "--plus",
        "c",
        "--suppressed",
    ]
    assert supplied_option_dests(parser, argv) == {
        "flag",
        "one",
        "maybe",
        "many",
        "plus",
        "suppressed",
    }
    assert supplied_option_dests(parser, ["--maybe", "value", "--many", "--plus"]) == {
        "maybe",
        "many",
        "plus",
    }


def test_reject_unused_options_skips_commands_with_their_own_parser() -> None:
    parser = build_parser()
    for command in sorted(OWN_PARSER_COMMANDS):
        reject_unused_options(parser, [command, "--sha256", "x"], command)


def test_reject_unused_options_allows_documented_and_global_options() -> None:
    parser = build_parser()
    reject_unused_options(parser, ["tree", "abc", "--include", "*", "--json"], "tree")
    reject_unused_options(parser, ["schema", "--token-file", "t", "--no-tor"], "schema")


def test_reject_unused_options_lists_flags_in_parser_order() -> None:
    parser = build_parser()
    with pytest.raises(GofileError) as exc:
        reject_unused_options(parser, ["tree", "abc", "--chunk-size", "2", "-w", "3"], "tree")
    assert exc.value.code == "INVALID_INPUT"
    assert str(exc.value) == (
        "Option(s) not used by 'gft tree': -w/--workers, --chunk-size. "
        "Run 'gft help tree' for its options."
    )


def _run(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], int]:
    monkeypatch.setattr(
        engine.runner,
        "Gofile",
        lambda **kw: SimpleNamespace(token=None, warnings=[], close=lambda: None),
    )
    monkeypatch.setattr(engine.runner, "execute", lambda *a, **k: {"ok": True})
    envelope, code, _ = engine.run(argv)
    return envelope, code


@pytest.mark.parametrize(
    "argv,command",
    [
        (["tree", "abc", "--chunk-size", "1048576"], "tree"),
        (["info", "abc", "--workers", "2"], "info"),
        (["i", "abc", "--workers", "2"], "info"),
        (["schema", "--sha256", "x"], "schema"),
        (["keygen", "--folder-id", "x"], "keygen"),
        (["upload", "src", "--member", "m"], "upload"),
        (["download", "abc", "--attribute", "name"], "download"),
        (["quota", "--recursive"], "quota"),
    ],
)
def test_engine_rejects_options_a_command_never_reads(
    argv: list[str], command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    envelope, code = _run(argv, monkeypatch)
    assert code == 2 and envelope["error"]["code"] == "INVALID_INPUT"
    assert f"not used by 'gft {command}'" in envelope["error"]["message"]
    assert f"gft help {command}" in envelope["error"]["message"]


def test_engine_keeps_global_options_and_documented_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    envelope, code = _run(
        [
            "tree",
            "abc",
            "--include",
            "*.txt",
            "--strict",
            "--json",
            "--no-tor",
            "--retry-guest",
            "--export-token",
            str(tmp_path / "token"),
        ],
        monkeypatch,
    )
    assert code == 0 and envelope["ok"] is True
    assert envelope["command"] == "tree"


def test_aliases_are_normalized_before_the_policy_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    for alias, canonical in ALIASES.items():
        if canonical in OWN_PARSER_COMMANDS:
            continue
        # --role belongs to controlplane-user-add only, so no alias may accept it.
        envelope, code = _run([alias, "abc", "--role", "admin"], monkeypatch)
        assert code == 2
        assert f"not used by 'gft {canonical}'" in envelope["error"]["message"]


def test_option_help_only_advertises_commands_that_accept_the_option() -> None:
    """A slash-separated command list in an option's help must be accurate.

    `--chunk-size` and `--encrypt-filenames` used to advertise `archive-upload`,
    which never read them, so the policy rejected them there even though the global
    `--help` text listed the command.
    """
    known = set(COMMANDS) | set(EXTENDED_COMMANDS) | set(ALIASES)
    checked = 0
    for action in build_parser()._actions:
        if not action.option_strings or action.dest == "help":
            continue
        help_text = action.help or ""
        if help_text.startswith("==SUPPRESS=="):
            continue
        head, sep, _rest = help_text.partition(": ")
        if not sep:
            continue
        commands = [part.strip() for part in head.split("/")]
        if any(" " in part or part not in known for part in commands):
            continue  # sub-actions such as "repo restore" are not top-level commands
        checked += 1
        for command in commands:
            canonical = ALIASES.get(command, command)
            if canonical in OWN_PARSER_COMMANDS:
                continue
            assert action.dest in allowed_option_dests(canonical), (
                f"--{action.dest} help lists {command!r}, which rejects it"
            )
    assert checked >= 10
