from __future__ import annotations

import json

import pytest

from gofile_tool.cli.engine import run
from gofile_tool.cli.output import emit, output_mode
from gofile_tool.cli.parser import build_parser


@pytest.mark.parametrize("mode", ["json", "plain", "rich"])
def test_output_formats(mode, capsys):
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "download",
        "error": None,
        "warnings": [],
        "data": {
            "files": [{"file": "[red]untrusted[/red].bin", "ok": True, "size": 3, "md5_ok": True}]
        },
    }
    emit(envelope, mode, no_color=True)
    text = capsys.readouterr().out
    assert "\x1b[" not in text
    if mode == "json":
        assert json.loads(text) == envelope
    assert "[red]untrusted[/red].bin" in text


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish", "powershell"])
def test_completion(shell):
    envelope, code, _ = run(["completion", shell])
    assert code == 0 and "gft" in envelope["data"]["script"]


def test_unknown_completion():
    envelope, code, _ = run(["completion", "tcsh"])
    assert code == 2
    assert "powershell" in envelope["error"]["message"]


def test_removed_tor_is_explicit_error():
    envelope, code, _ = run(["stop-tor"])
    assert code == 2 and "Tor" in envelope["error"]["message"]


def test_json_priority():
    args = build_parser().parse_args(["doctor", "--format", "rich", "--json"])
    assert output_mode(args) == "json"


@pytest.mark.parametrize(
    "item,label",
    [
        ({"name": "metadata.txt", "size": 3}, "listed"),
        ({"file": "planned.txt", "size": 3, "ok": True, "planned": True}, "planned"),
    ],
)
def test_metadata_and_plans_are_not_rendered_as_transfer_failures(item, label, capsys):
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "tree",
        "error": None,
        "warnings": [],
        "data": {"files": [item]},
    }
    emit(envelope, "rich", no_color=True)
    text = capsys.readouterr().out
    assert label in text and item.get("file", item.get("name")) in text
    assert "✗" not in text


def test_fish_completion_covers_commands_and_flags_for_all_entrypoints():
    import shlex

    from gofile_tool.cli.completion import completion
    from gofile_tool.cli.parser import ALIASES, COMMANDS, EXTENDED_COMMANDS

    entries = [shlex.split(line) for line in completion("fish").splitlines()]
    expected_commands = set(
        COMMANDS
        + EXTENDED_COMMANDS
        + list(ALIASES)
        + [
            "check",
            "ck",
            "profile",
            "profiles",
            "config",
            "pf",
            "queue",
            "q",
            "skill",
            "sk",
            "plugin",
            "mcp",
            "commands",
            "examples",
            "state",
        ]
    )
    expected_flags = {flag for action in build_parser()._actions for flag in action.option_strings}
    for executable in ("gft", "gofile-tool", "gf"):
        lines = [parts for parts in entries if parts[parts.index("-c") + 1] == executable]
        commands = set()
        flags = set()
        for parts in lines:
            if "-a" in parts:
                commands.update(parts[parts.index("-a") + 1].split())
            if "-l" in parts:
                flags.add("--" + parts[parts.index("-l") + 1])
            if "-s" in parts:
                flags.add("-" + parts[parts.index("-s") + 1])
        assert commands == expected_commands
        from gofile_tool.jobs.download_queue import queue_parser
        from gofile_tool.jobs.temp_downloads import _parser

        expected_flags.update(
            {flag for action in _parser()._actions for flag in action.option_strings}
            | {flag for action in queue_parser()._actions for flag in action.option_strings}
            | {"-p", "--profile", "--config"}
        )
        expected_flags.update({"--group", "--search", "--count"})
        assert flags == expected_flags


def test_output_mode_honors_argv_when_args_is_none(monkeypatch):
    """F006c: Early errors before parse_args succeed still honor --json and --format."""
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert output_mode(None, ["--json"]) == "json"
    assert output_mode(None, ["--format", "plain"]) == "plain"
    assert output_mode(None, ["--format=json"]) == "json"
    assert output_mode(None, ["--format", "unknown"]) == "rich"
    assert output_mode(None, ["--format=unknown"]) == "rich"
    assert output_mode(None, ["--format"]) == "rich"
    assert output_mode(None, None) == "rich"


def test_powershell_completion_registers_a_native_completer():
    from gofile_tool.cli.completion import completion

    script = completion("powershell")
    assert script.count("Register-ArgumentCompleter -Native") == 1
    assert "'gft'" in script and "'gf'" in script
    assert "'--json'" in script
    assert "CompletionResult" in script
