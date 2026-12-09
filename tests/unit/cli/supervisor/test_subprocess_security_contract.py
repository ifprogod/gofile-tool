"""The CLI launches trusted executables without a shell and reports cleanup honestly."""

import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gofile_tool.authentication import provider
from gofile_tool.cli import supervisor


def test_browser_provider_uses_fixed_worker_and_stdin_without_shell(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout='{"wt":"signed"}'))
    monkeypatch.setattr(provider.subprocess, "run", run)
    token = "synthetic-token-not-real"
    assert provider.BrowserTokenProvider().get(token) == "signed"
    args, kwargs = run.call_args
    assert args[0] == [sys.executable, "-m", "gofile_tool.authentication.browser"]
    assert token not in repr(args[0])
    assert json.loads(kwargs["input"])["token"] == token
    assert kwargs["shell"] is False


def test_watch_uses_no_shell_and_untrusted_payload_on_stdin(monkeypatch):
    process = Mock(returncode=0)
    process.communicate.return_value = ("ok", "")
    popen = Mock(return_value=process)
    monkeypatch.setattr(subprocess, "Popen", popen)
    payload = "synthetic-token-not-real"
    command = [sys.executable, "-m", "gofile_tool.cli.subprocess_worker"]
    assert supervisor.watch(command, payload, 10) == ("ok", "", 0)
    args, kwargs = popen.call_args
    assert args[0] == command and payload not in repr(args[0])
    assert kwargs["shell"] is False
    process.communicate.assert_called_once_with(payload, timeout=10)


def test_windows_taskkill_uses_owned_pid_and_system_path_without_shell(monkeypatch):
    process = Mock(pid=123)
    process.poll.return_value = None
    run = Mock()
    monkeypatch.setattr(supervisor.entry, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.worker, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        supervisor.process, "windows_taskkill_path", lambda: r"C:\Windows\System32\taskkill.exe"
    )
    monkeypatch.setattr(subprocess, "run", run)
    supervisor.terminate_tree(process)
    args, kwargs = run.call_args
    assert args[0] == [r"C:\Windows\System32\taskkill.exe", "/PID", "123", "/T", "/F"]
    assert kwargs["shell"] is False
    process.kill.assert_called_once()


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("worker", 1), KeyboardInterrupt()])
def test_cleanup_message_does_not_claim_descendants_were_killed(monkeypatch, capsys, error):
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--lang", "en", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", Mock(side_effect=error))
    with pytest.raises(SystemExit):
        supervisor.entrypoint()
    message = json.loads(capsys.readouterr().out)["error"]["message"].lower()
    assert "termination may be incomplete" in message
    assert "tree terminated" not in message
