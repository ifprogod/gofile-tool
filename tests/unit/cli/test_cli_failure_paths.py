"""Cancellation, diagnostics, output and credential cleanup fault injection."""

import json
import os
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.cli import commands, engine, output, supervisor
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError


def test_unused_token_export(tmp_path):
    engine.save_token(tmp_path / "no-token", None)
    assert not (tmp_path / "no-token").exists()


def test_password_environment_validation(monkeypatch):
    monkeypatch.delenv("ABSENT_GFT_TEST_PASSWORD", raising=False)
    assert engine.run(["i", "abc", "--password-env", "ABSENT_GFT_TEST_PASSWORD"])[1] == 2


@pytest.mark.parametrize(
    "failure,code", [(KeyboardInterrupt(), 130), (RuntimeError("internal"), 6)]
)
def test_engine_catches_unexpected_failures(monkeypatch, failure, code):
    monkeypatch.setattr(engine.runner, "execute", Mock(side_effect=failure))
    assert engine.run(["doctor"])[1] == code


@pytest.mark.parametrize("unlink_failure", [False, True])
def test_export_cleanup_after_failed_construction(monkeypatch, tmp_path, unlink_failure):
    monkeypatch.setattr(engine.runner, "Gofile", Mock(side_effect=ValueError("invalid")))
    if unlink_failure:
        monkeypatch.setattr(os, "unlink", Mock(side_effect=OSError("denied")))
    assert engine.run(["doctor", "--export-token", str(tmp_path / "token")])[1] == 2


@pytest.mark.parametrize("token", [None, "existing-token"])
def test_credentials_before_execution(monkeypatch, tmp_path, token):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(engine.runner, "execute", lambda *args: {})
    args = ["schema", "--export-token", str(tmp_path / "token"), "--browser-no-sandbox"]
    if token:
        monkeypatch.setenv("GOFILE_TOKEN", token)
    envelope, code, _ = engine.run(args)
    assert code == 0 and envelope["warnings"]
    assert (tmp_path / "token").exists() == bool(token)


@pytest.mark.parametrize(
    "token,auth_mode", [(None, "browser"), ("owner", "browser"), ("owner", "api")]
)
def test_doctor_without_target(monkeypatch, token, auth_mode):
    client = Gofile(token=token)
    client.token = token

    def account():
        client.token = "guest"

    monkeypatch.setattr(client, "new_account", account)
    client.provider = SimpleNamespace(get=Mock(), script_sha256="hash")
    args = build_parser().parse_args(
        ["doctor", "--auth-mode", auth_mode, "--proxy", "http://localhost:8888"]
    )
    client.proxy = args.proxy
    result = commands.execute(client, args, None, {})
    assert result["account_available"]
    assert result["proxy_mode"] == "explicit-only"


def test_upload_requires_export_and_preserves_partial(monkeypatch):
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    assert engine.run(["up", "any-file"])[1] == 2
    monkeypatch.setattr(Gofile, "upload", lambda *a, **kw: {"ok": False, "file_id": "uploaded"})
    monkeypatch.setenv("GOFILE_TOKEN", "owner")
    envelope, code, _ = engine.run(["up", "any-file"])
    assert code == 5 and envelope["data"]["file_id"] == "uploaded"
    with pytest.raises(GofileError):
        commands.execute(None, SimpleNamespace(cmd="unknown"), None, {})


@pytest.mark.parametrize("mode", ["plain", "rich"])
def test_render_failures_warnings_and_nonfile_data(mode, capsys):
    envelope = {
        "ok": False,
        "command": "download",
        "data": {
            "files": [
                {
                    "file": "bad",
                    "ok": False,
                    "warnings": ["warning"],
                    "error": {"message": "failed"},
                }
            ]
        },
        "error": {"code": "TEST", "message": "error"},
        "warnings": ["top warning"],
    }
    output.emit(envelope, mode, no_color=True)
    envelope["data"] = {"metadata": 1}
    output.emit(envelope, mode, no_color=True)
    envelope["data"] = None
    output.emit(envelope, mode, no_color=True)
    assert "error" in capsys.readouterr().out


def test_explicit_output_mode():
    assert output.output_mode(build_parser().parse_args(["doctor", "--format", "plain"])) == "plain"


@pytest.mark.parametrize("already_exited", [True, False])
def test_process_cleanup_branches(monkeypatch, already_exited):
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    process = Mock(pid=123)
    monkeypatch.setattr(
        supervisor.entry,
        "os",
        SimpleNamespace(name="posix", killpg=Mock(side_effect=ProcessLookupError())),
    )
    monkeypatch.setattr(
        supervisor.process,
        "os",
        SimpleNamespace(name="posix", killpg=Mock(side_effect=ProcessLookupError())),
    )
    monkeypatch.setattr(
        supervisor.worker,
        "os",
        SimpleNamespace(name="posix", killpg=Mock(side_effect=ProcessLookupError())),
    )
    supervisor.terminate_tree(process)
    monkeypatch.setattr(supervisor.entry, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.worker, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(subprocess, "run", Mock())
    monkeypatch.setattr(
        supervisor.process, "windows_taskkill_path", lambda: r"C:\Windows\System32\taskkill.exe"
    )
    process.poll.return_value = 0 if already_exited else None
    supervisor.terminate_tree(process)


def test_rich_supervisor_spinner(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--format", "rich"])
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    envelope = engine.empty_envelope()
    envelope.update(ok=True, command="doctor")
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: (json.dumps(envelope), "", 0))
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 0


def test_supervisor_nonpositive_deadline(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--deadline", "0", "--json"])
    with pytest.raises(SystemExit) as error:
        supervisor.entrypoint()
    assert error.value.code == 2


def test_worker_main_serializes_engine_result(monkeypatch, capsys):
    import io

    from gofile_tool.cli import subprocess_worker as worker

    envelope = engine.empty_envelope()
    monkeypatch.setattr(sys, "stdin", io.StringIO('["info", "fixture"]'))
    executor = Mock(return_value=(envelope, 3, None))
    monkeypatch.setattr(worker, "run", executor)
    assert worker.main() == 3
    executor.assert_called_once_with(["info", "fixture"])
    assert json.loads(capsys.readouterr().out) == envelope


def test_worker_main_routes_stdin_token_without_environment(monkeypatch, capsys):
    import io

    from gofile_tool.cli import subprocess_worker as worker

    envelope = engine.empty_envelope()
    request = {"argv": ["info", "fixture"], "token": "fixture-worker-token"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    executor = Mock(return_value=(envelope, 0, None))
    monkeypatch.setattr(worker, "run", executor)
    assert worker.main() == 0
    executor.assert_called_once_with(["info", "fixture"], token_override="fixture-worker-token")
    assert "fixture-worker-token" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "worker_payload",
    [
        {"argv": ["info", "fixture"], "token": 3},
        {"argv": ["info", 4], "token": "fixture"},
        {"argv": ["info", "fixture"]},
        ["info", 4],
    ],
)
def test_worker_main_rejects_invalid_stdin_envelopes(monkeypatch, worker_payload):
    import io

    from gofile_tool.cli import subprocess_worker as worker

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(worker_payload)))
    with pytest.raises(ValueError, match="Invalid supervised worker request"):
        worker.main()


def test_plain_output_includes_warnings(capsys):
    envelope = {
        "ok": False,
        "command": "doctor",
        "data": None,
        "error": {"code": "INVALID_INPUT", "message": "bad input"},
        "warnings": ["important safety warning"],
    }
    output.emit(envelope, "plain")
    assert "important safety warning" in capsys.readouterr().out


def test_worker_result_reemits_streamed_json_lines(capsys):
    """--stream-json events precede the envelope; parsing must survive both."""
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    stdout = (
        json.dumps({"schema_version": "1", "event": "upload_start", "total_files": 1})
        + "\n"
        + json.dumps({"schema_version": "1", "event": "file_done", "file": "a.bin"})
        + "\n"
        + json.dumps({"ok": True, "data": {"file_id": "f1"}})
        + "\n"
    )
    envelope, code = _process_worker_result(stdout, "", 0, engine.empty_envelope())
    assert code == 0
    assert envelope["ok"] is True and envelope["data"]["file_id"] == "f1"
    emitted = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert [ev.get("event") for ev in emitted] == ["upload_start", "file_done"]


def test_worker_result_prefers_envelope_over_trailing_progress(capsys):
    """A progress event printed after the envelope must not replace it."""
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    stdout = (
        json.dumps({"schema_version": "1", "event": "upload_start", "total_files": 1})
        + "\n"
        + json.dumps({"schema_version": "1", "ok": True, "data": {"file_id": "f1"}})
        + "\n"
        + json.dumps({"schema_version": "1", "event": "file_done", "file": "a.bin"})
        + "\n"
    )
    envelope, code = _process_worker_result(stdout, "", 0, engine.empty_envelope())
    assert code == 0
    assert envelope["ok"] is True and envelope["data"]["file_id"] == "f1"
    # Both progress events are re-emitted for the CLI consumer.
    replayed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e.get("event") for e in replayed] == ["upload_start", "file_done"]


def test_worker_result_rejects_progress_only_output():
    """Events without any envelope-shaped line must take the WORKER_ERROR path."""
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    stdout = (
        json.dumps({"schema_version": "1", "event": "upload_start", "total_files": 1})
        + "\n"
        + json.dumps({"schema_version": "1", "event": "file_done", "file": "a.bin"})
        + "\n"
    )
    envelope, code = _process_worker_result(stdout, "", 0, engine.empty_envelope())
    assert code == 6
    assert envelope["error"]["code"] == "WORKER_ERROR"


def test_worker_result_still_rejects_non_json_output():
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    envelope, code = _process_worker_result("total garbage\n", "", 0, engine.empty_envelope())
    assert code == 6
    assert envelope["error"]["code"] == "WORKER_ERROR"


def test_worker_result_keeps_legacy_single_object_output():
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    payload = json.dumps({"ok": True, "data": {"n": 1}})
    envelope, code = _process_worker_result(payload, "", 0, engine.empty_envelope())
    assert code == 0
    assert envelope["data"] == {"n": 1}


def test_worker_result_tolerates_blanks_garbage_and_non_object_json(capsys):
    """Blank lines, prose, and bare JSON scalars around events must not break parsing."""
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    stdout = (
        "\n"
        + "starting up...\n"
        + json.dumps({"schema_version": "1", "event": "upload_start"})
        + "\n"
        + "\n"
        + "42\n"
        + json.dumps({"ok": True, "data": {}})
        + "\n"
    )
    envelope, code = _process_worker_result(stdout, "", 0, engine.empty_envelope())
    assert code == 0 and envelope["ok"] is True
    events = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip().startswith("{")
    ]
    assert [ev.get("event") for ev in events] == ["upload_start"]


def test_website_script_baseline_warns_on_change(monkeypatch, tmp_path):
    from gofile_tool.cli.commands import _record_website_script_sha

    monkeypatch.setattr("gofile_tool.telemetry.state_dir", lambda: tmp_path / "state")
    warnings = []
    _record_website_script_sha("aaa111", warnings)  # first run: silent baseline
    _record_website_script_sha("aaa111", warnings)  # unchanged: silent
    assert warnings == []
    _record_website_script_sha("bbb222", warnings)  # changed: warns with both shas
    assert len(warnings) == 1
    assert "aaa111" in warnings[0] and "bbb222" in warnings[0]
    baseline = tmp_path / "state" / "website-script.sha256"
    assert baseline.read_text().strip() == "bbb222"


def test_website_script_baseline_is_best_effort(monkeypatch, tmp_path):
    from pathlib import Path

    from gofile_tool.cli.commands import _record_website_script_sha

    monkeypatch.setattr("gofile_tool.telemetry.state_dir", lambda: tmp_path / "state")
    warnings = []
    _record_website_script_sha(None, warnings)  # no sha: nothing recorded
    assert warnings == [] and not (tmp_path / "state").exists()

    # an unreadable baseline behaves like a first run
    baseline = tmp_path / "state" / "website-script.sha256"
    baseline.parent.mkdir(parents=True)
    baseline.write_text("old\n")
    monkeypatch.setattr(Path, "read_text", Mock(side_effect=OSError("denied")))
    _record_website_script_sha("newsha", warnings)
    assert warnings == []

    # an unwritable state file never fails the report
    monkeypatch.setattr(Path, "write_text", Mock(side_effect=OSError("denied")))
    _record_website_script_sha("newsha2", warnings)
    assert warnings == []


def test_worker_result_forwards_provider_notices(capsys):
    """gft-notice lines reach the user's stderr; other worker stderr stays hidden."""
    from gofile_tool.cli.supervisor.worker import _process_worker_result

    stdout = json.dumps({"schema_version": "1", "ok": True, "data": {}}) + "\n"
    stderr = (
        "gft-notice: quickjs token provider unavailable — used the browser provider\n"
        "internal noise that must not leak\n"
    )
    envelope, code = _process_worker_result(stdout, stderr, 0, engine.empty_envelope())
    assert code == 0 and envelope["ok"] is True
    err = capsys.readouterr().err
    assert "gft-notice:" in err
    assert "internal noise" not in err
