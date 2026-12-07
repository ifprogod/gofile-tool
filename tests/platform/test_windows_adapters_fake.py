"""Windows adapter contracts with mocks on any OS; NOT native Windows execution."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gofile_tool.cli import supervisor
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file


@pytest.mark.parametrize("initial", [b"", b"0"])
def test_mock_windows_lock_byte_protocol(tmp_path, monkeypatch, initial):
    path = tmp_path / "lock"
    path.write_bytes(initial)
    fd = os.open(path, os.O_RDWR)
    adapter = SimpleNamespace(LK_NBLCK=7, locking=Mock())
    monkeypatch.setitem(sys.modules, "msvcrt", adapter)
    try:
        lock_file(fd, platform="nt")
        adapter.locking.assert_called_once_with(fd, 7, 1)
        assert path.read_bytes() == b"0"
    finally:
        os.close(fd)


def test_mock_windows_busy_maps_to_error(tmp_path, monkeypatch):
    path = tmp_path / "lock"
    path.write_bytes(b"0")
    fd = os.open(path, os.O_RDWR)
    adapter = SimpleNamespace(LK_NBLCK=7, locking=Mock(side_effect=OSError("locked")))
    monkeypatch.setitem(sys.modules, "msvcrt", adapter)
    try:
        with pytest.raises(GofileError) as e:
            lock_file(fd, platform="nt")
        assert e.value.code == "BUSY"
    finally:
        os.close(fd)


def test_mock_windows_termination_uses_tree_flag(monkeypatch):
    monkeypatch.setattr(supervisor, "os", SimpleNamespace(name="nt"))
    call = Mock()
    monkeypatch.setattr(supervisor.subprocess, "run", call)
    monkeypatch.setattr(
        supervisor, "windows_taskkill_path", lambda: r"C:\Windows\System32\taskkill.exe"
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
    monkeypatch.setattr(supervisor, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        supervisor, "windows_taskkill_path", Mock(side_effect=OSError("system path unavailable"))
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
