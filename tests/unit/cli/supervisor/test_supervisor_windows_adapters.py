"""Windows termination adapter contracts with mocks on any OS; NOT native Windows execution."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gofile_tool.cli import supervisor


def test_mock_windows_termination_uses_tree_flag(monkeypatch):
    monkeypatch.setattr(supervisor.entry, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.worker, "os", SimpleNamespace(name="nt"))
    call = Mock()
    monkeypatch.setattr(subprocess, "run", call)
    monkeypatch.setattr(
        supervisor.process, "windows_taskkill_path", lambda: r"C:\Windows\System32\taskkill.exe"
    )
    proc = Mock(pid=123)
    proc.poll.return_value = None
    supervisor.terminate_tree(proc)
    assert call.call_args.args[0] == [
        r"C:\Windows\System32\taskkill.exe",
        "/PID",
        "123",
        "/T",
        "/F",
    ]
    proc.kill.assert_called_once()
    proc.communicate.assert_called_once()


def test_mock_windows_taskkill_resolves_system_directory(monkeypatch):
    import ctypes

    def get_system_dir(buffer, capacity):
        value = r"C:\Windows\System32"
        buffer.value = value
        return len(value)

    fake_dll = SimpleNamespace(GetSystemDirectoryW=get_system_dir)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: fake_dll, raising=False)
    assert supervisor.windows_taskkill_path() == r"C:\Windows\System32\taskkill.exe"


def test_mock_windows_failure_still_kills_parent(monkeypatch):
    monkeypatch.setattr(supervisor.entry, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(supervisor.worker, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        supervisor.process,
        "windows_taskkill_path",
        Mock(side_effect=OSError("system path unavailable")),
    )
    proc = Mock(pid=123)
    proc.poll.return_value = None
    with pytest.raises(OSError, match="system path unavailable"):
        supervisor.terminate_tree(proc)
    proc.kill.assert_called_once()
    proc.communicate.assert_called_once()


@pytest.mark.parametrize("value,count", [("", 0), ("C:\\Windows", 32768), ("relative", 8)])
def test_mock_windows_invalid_system_directory_rejected(monkeypatch, value, count):
    import ctypes

    def get_system_dir(buffer, capacity):
        buffer.value = value
        return count

    fake_dll = SimpleNamespace(GetSystemDirectoryW=get_system_dir)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: fake_dll, raising=False)
    with pytest.raises(OSError, match="Cannot determine"):
        supervisor.windows_taskkill_path()
