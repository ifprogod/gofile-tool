import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from gofile_tool.cli import supervisor
from gofile_tool.errors import GofileError


@pytest.mark.parametrize(
    "error,expected",
    [(subprocess.TimeoutExpired("x", 1), 4), (KeyboardInterrupt(), 130), (OSError(), 6)],
)
def test_supervisor_failure_envelopes(monkeypatch, capsys, error, expected):
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", Mock(side_effect=error))
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    assert e.value.code == expected and not json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", "one line"),
        ("x" * 8195 + "\\n", "one line"),
        ("x" * 8193, "one line"),
        ("bad token\\n", "Invalid token"),
    ],
)
def test_token_stdin_rejects_empty_oversized_or_invalid_values(monkeypatch, raw, expected):
    from io import StringIO

    monkeypatch.setattr(sys, "stdin", StringIO(raw))
    with pytest.raises(GofileError, match=expected):
        supervisor._read_token_stdin()


def test_token_stdin_requires_non_tty(monkeypatch):
    class TTY:
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", TTY())
    with pytest.raises(GofileError, match="piped or redirected"):
        supervisor._read_token_stdin()


@pytest.mark.parametrize(
    "argv,token_env",
    [
        (["gft", "guest", "--export-token", "out", "--token-stdin", "--json"], None),
        (["gft", "info", "CODE", "--token-stdin", "--token-file", "private", "--json"], None),
        (["gft", "info", "CODE", "--token-stdin", "--token-pool", "pool", "--json"], None),
        (["gft", "info", "CODE", "--token-stdin", "--token-keyring", "svc:acct", "--json"], None),
        (["gft", "info", "CODE", "--token-stdin", "--json"], "fixture-env-token"),
    ],
)
def test_supervisor_rejects_invalid_token_stdin_combinations(monkeypatch, capsys, argv, token_env):
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    if token_env:
        monkeypatch.setenv("GOFILE_TOKEN", token_env)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("fixture-token\\n"))
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_INPUT"


@pytest.mark.parametrize(
    "source",
    [["--token-pool", "pool"], ["--token-keyring", "svc:acct"]],
)
def test_login_export_never_prompts_when_a_token_source_is_given(monkeypatch, capsys, source):
    monkeypatch.setattr(sys, "argv", ["gft", "login", "--export-token", "out", *source, "--json"])
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(""))
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "login",
        "data": {},
        "error": None,
        "warnings": [],
    }
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: (json.dumps(envelope), "", 0))
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 0
    assert json.loads(capsys.readouterr().out) == envelope


def test_supervisor_routes_completion_to_raw_local_output(monkeypatch, capsys):
    from gofile_tool.cli import engine

    monkeypatch.setattr(sys, "argv", ["gft", "completion", "bash"])
    monkeypatch.setattr(engine, "main", lambda argv: print("complete -W 'gft' gft\n", end="") or 0)
    watch = Mock(side_effect=AssertionError("completion must stay local"))
    monkeypatch.setattr(supervisor.entry, "watch", watch)
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 0
    assert capsys.readouterr().out == "complete -W 'gft' gft\n"
    watch.assert_not_called()


def test_supervisor_success(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gft", "i", "abc", "--json"])
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "info",
        "data": {},
        "error": None,
        "warnings": [],
    }
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: (json.dumps(envelope), "", 0))
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    assert e.value.code == 0 and json.loads(capsys.readouterr().out) == envelope


def test_supervisor_malformed_worker(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: ("not json", "", 0))
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    assert e.value.code == 6
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "WORKER_ERROR"


def test_bad_args_json_even_on_terminal(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gft", "unknown", "--json"])
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    with pytest.raises(SystemExit):
        supervisor.entrypoint()
    assert not json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["gft", "help", "info"], "--page-size"),
        (["gft", "download", "--help"], "--out"),
        (["gft", "mkdir", "--help"], "--value"),
    ],
)
def test_help_is_command_specific_and_does_not_start_worker(monkeypatch, capsys, argv, expected):
    monkeypatch.setattr(sys, "argv", argv)
    watch = Mock(side_effect=AssertionError("help must not start worker"))
    monkeypatch.setattr(supervisor.entry, "watch", watch)
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 0
    output = capsys.readouterr().out
    assert expected in output
    assert "usage: gft " in output
    watch.assert_not_called()
