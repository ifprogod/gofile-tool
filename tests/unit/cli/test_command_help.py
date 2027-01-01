from types import SimpleNamespace

import pytest

from gofile_tool.cli import engine
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.parser import (
    ALIASES,
    COMMANDS,
    _help_example,
    command_help_text,
    help_text_for_argv,
)
from gofile_tool.errors import GofileError


def _flat(text: str) -> str:
    """Return the help text on one line: a sentence may be wrapped at the terminal width."""
    return " ".join(text.split())


@pytest.mark.parametrize(
    "command,expected",
    [
        ("info", "--page-size"),
        ("download", "--out"),
        ("upload", "--folder-id"),
        ("mkdir", "--value"),
        ("move", "--destination"),
        ("search", "--query"),
        ("empty-recycle", "--yes"),
    ],
)
def test_command_help_is_scoped_and_shows_required_options(command, expected):
    text = command_help_text(command)
    assert f"usage: gft {command}" in text
    assert expected in text
    assert "--content-filter" not in text if command != "info" else "--content-filter" in text
    assert "raw token arguments are not supported" in _flat(text)


def test_help_alias_and_both_entry_forms():
    assert "usage: gft info" in help_text_for_argv(["help", "i"])
    assert "usage: gft download" in help_text_for_argv(["download", "CODE", "--help"])
    assert help_text_for_argv(["info", "CODE"]) is None


def test_state_help_lists_its_roots_options_and_nothing_else():
    text = help_text_for_argv(["help", "state"])
    assert text is not None
    assert "usage: gft state" in text
    for flag in ("--job-dir", "--queue-dir", "--lock-dir", "--cache-dir", "--json"):
        assert flag in text, flag
    assert "--folder-id" not in text
    assert "--token-file" not in text


@pytest.mark.parametrize("command", sorted(set(COMMANDS + EXTENDED_COMMANDS)))
def test_every_command_has_focused_help(command):
    text = command_help_text(command)
    assert f"usage: gft {command}" in text


@pytest.mark.parametrize("alias,canonical", sorted(ALIASES.items()))
def test_every_cli_alias_has_help(alias, canonical):
    assert f"usage: gft {canonical}" in command_help_text(alias)


def test_help_overview_malformed_form_and_example_fallback():
    assert "Gofile file transfers" in help_text_for_argv(["help"])
    assert "Gofile file transfers" in help_text_for_argv(["help", "--help"])
    with pytest.raises(GofileError):
        help_text_for_argv(["help", "info", "extra"])
    assert _help_example("not-a-command") == "gft not-a-command --help"


def test_engine_rejects_token_stdin_without_installed_supervisor():
    envelope, code, _ = engine.run(["info", "CONTENT_ID", "--token-stdin"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_engine_accepts_worker_credential_without_environment(monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    created = []

    def make_client(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(warnings=[])

    monkeypatch.setattr(engine.runner, "Gofile", make_client)
    envelope, code, _ = engine.run(["schema", "--json"], token_override="fixture-worker-token")
    assert code == 0 and envelope["ok"]
    assert created[0]["token"] == "fixture-worker-token"
    assert "GOFILE_TOKEN" not in __import__("os").environ


@pytest.mark.parametrize("token", ["", "fixture with space", "x" * 8193])
def test_engine_rejects_invalid_worker_credential(monkeypatch, token):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    envelope, code, _ = engine.run(["info", "CONTENT_ID"], token_override=token)
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


@pytest.mark.parametrize(
    "argv,token_env",
    [
        (["guest", "--export-token", "guest.token"], None),
        (["info", "CONTENT_ID", "--token-file", "private.token"], None),
        (["info", "CONTENT_ID"], "fixture-env-token"),
    ],
)
def test_engine_rejects_conflicting_worker_credential_sources(monkeypatch, argv, token_env):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    if token_env:
        monkeypatch.setenv("GOFILE_TOKEN", token_env)
    envelope, code, _ = engine.run(argv, token_override="fixture-worker-token")
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_upload_help_explains_conditional_requirements():
    text = _flat(command_help_text("upload"))
    assert "Guest uploads require --export-token FILE" in text
    assert "recursive uploads require --folder-id and --job-dir" in text


def test_raw_token_argument_is_not_supported():
    from gofile_tool.cli.parser import build_parser

    with pytest.raises(GofileError):
        build_parser().parse_args(["info", "CONTENT_ID", "--token", "secret-value"])


def test_help_unknown_command_is_structured_input_error():
    with pytest.raises(GofileError) as error:
        command_help_text("not-a-command")
    assert error.value.code == "INVALID_INPUT"
