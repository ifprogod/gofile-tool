"""Windows lock-byte adapter contracts with mocks on any OS; NOT native Windows execution."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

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
