"""Supervisor stderr reporting never exposes untrusted worker output."""

import json
from unittest.mock import Mock

import pytest


def test_supervisor_reports_worker_stderr_without_exposing_content(monkeypatch, capsys):
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: ("not json", "boom detail", 1))
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 6
    assert out["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert "boom detail" not in json.dumps(out)


def test_supervisor_deadline_reports_stderr_without_exposing_content(monkeypatch, capsys):
    import subprocess
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(
        supervisor.entry,
        "watch",
        Mock(side_effect=subprocess.TimeoutExpired("x", 1, stderr="partial log")),
    )
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 4
    assert out["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert "partial log" not in json.dumps(out)


def test_supervisor_quiet_on_success(monkeypatch, capsys):
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "i", "abc", "--json"])
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "info",
        "data": {},
        "error": None,
        "warnings": [],
    }
    monkeypatch.setattr(
        supervisor.entry, "watch", lambda *a, **kw: (json.dumps(envelope), "noise", 0)
    )
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 0 and out["warnings"] == []


def test_stderr_tail_bytes_and_bounds():
    from gofile_tool.cli.supervisor import stderr_tail

    assert stderr_tail(None) == ""
    assert stderr_tail(b"abc\n") == "abc"
    assert stderr_tail("x" * 600) == "x" * 500


@pytest.mark.parametrize("timeout", [False, True])
def test_supervisor_never_surfaces_untrusted_stderr(monkeypatch, capsys, timeout):
    import secrets
    import subprocess
    import sys

    from gofile_tool.cli import supervisor

    # Generated test values, not credentials; the child may log a token the
    # supervisor has never seen, so argv-only redaction is insufficient.
    fixture_secret = secrets.token_urlsafe(32)
    fixture_stderr = "worker output contains " + fixture_secret
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    if timeout:
        fake_watch = Mock(side_effect=subprocess.TimeoutExpired("x", 1, stderr=fixture_stderr))
    else:
        fake_watch = Mock(return_value=("not json", fixture_stderr, 1))
    monkeypatch.setattr(supervisor.entry, "watch", fake_watch)
    with pytest.raises(SystemExit) as exc:
        supervisor.entrypoint()
    result = capsys.readouterr()
    output = json.loads(result.out)
    assert exc.value.code == (4 if timeout else 6)
    assert output["warnings"]
    assert fixture_secret not in result.out
    assert fixture_secret not in result.err


def test_supervisor_withholds_stderr_from_real_child(monkeypatch, capsys):
    import secrets
    import sys

    from gofile_tool.cli import supervisor

    fixture_secret = secrets.token_urlsafe(32)
    watch = supervisor.watch

    def run_child(_command, _input, deadline, *, env=None):
        program = "import sys; sys.stderr.write(sys.stdin.read()); sys.exit(1)"
        return watch([sys.executable, "-c", program], fixture_secret, deadline, env=env)

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", run_child)
    with pytest.raises(SystemExit) as exc:
        supervisor.entrypoint()
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert exc.value.code == 6
    assert data["error"]["code"] == "WORKER_ERROR"
    assert data["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert fixture_secret not in out.out and fixture_secret not in out.err
