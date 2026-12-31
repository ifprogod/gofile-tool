"""Frontend commands reject --lang before their parsers interpret its value."""

import json
import sys

import pytest

from gofile_tool import i18n
from gofile_tool.cli.option_policy import reject_frontend_lang
from gofile_tool.errors import GofileError

COMMANDS = ("check", "queue", "profile", "skill", "plugin", "commands", "examples")


def _invoke(
    argv: list[str],
    expected_code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> str:
    from gofile_tool.cli.supervisor import entrypoint

    monkeypatch.setattr(i18n, "LANG", "en")
    monkeypatch.setattr(sys, "argv", ["gft", *argv])
    with pytest.raises(SystemExit) as result:
        entrypoint()
    assert result.value.code == expected_code
    return capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--lang", "vi"], "gft {0} không nhận --lang."),
        (["--lang=en"], "gft {0} does not accept --lang."),
    ],
    ids=["vi", "en"],
)
def test_frontend_rejects_lang_by_name(
    command: str,
    options: list[str],
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    envelope = json.loads(_invoke([command, *options, "--json"], 2, monkeypatch, capsys))
    assert envelope["schema_version"] == "1"
    assert envelope["command"] == command
    assert envelope["ok"] is False
    assert envelope["data"] is None
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["message"] == message.format(command)
    assert envelope["error"]["suggestion"] == f"gft help {command}"


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--lang", "vi"], "gft {0} không nhận --lang."),
        (["--lang=vi"], "gft {0} không nhận --lang."),
    ],
    ids=["separate", "equals"],
)
def test_frontend_rejects_the_global_lang_spelling(
    command: str,
    options: list[str],
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`gft --lang vi check` reaches dispatch with the flag unconsumed, so name it there too."""
    envelope = json.loads(_invoke([*options, command, "--json"], 2, monkeypatch, capsys))
    # Raised before a parser owns the command, so the usage envelope reports `command: null`.
    assert envelope["command"] is None
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["message"] == message.format(command)
    assert envelope["error"]["suggestion"] == f"gft help {command}"


@pytest.mark.parametrize("command", COMMANDS)
def test_frontend_help_omits_lang(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    help_text = _invoke(["help", command], 0, monkeypatch, capsys)
    assert f"gft {command}" in help_text
    assert "--lang" not in help_text


def test_frontend_without_lang_still_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    output = _invoke(["commands", "check", "--count", "--json"], 0, monkeypatch, capsys)
    envelope = json.loads(output)
    assert envelope["ok"] is True
    assert envelope["data"]["count"] == 1


def test_frontend_lang_policy_leaves_other_arguments_to_the_parser() -> None:
    reject_frontend_lang([])
    reject_frontend_lang(["commands", "--", "--lang"])
    reject_frontend_lang(["check", "--language"])
    reject_frontend_lang(["mcp", "--lang", "vi"])
    reject_frontend_lang(["state", "--lang", "vi"])
    reject_frontend_lang(["tree", "--lang", "vi"])


def test_frontend_lang_policy_names_the_canonical_command_after_an_action() -> None:
    with pytest.raises(GofileError) as rejected:
        reject_frontend_lang(["q", "list", "--lang=vi"])
    assert rejected.value.suggestion == "gft help queue"


def test_frontend_lang_policy_leaves_the_parsed_forms_alone() -> None:
    """`--` ends the search, and a global `--lang` ahead of a shared-parser command is not ours."""
    reject_frontend_lang(["commands", "--", "--lang", "vi"])
    reject_frontend_lang(["--lang", "vi", "state", "--json"])
    reject_frontend_lang(["--lang"])
