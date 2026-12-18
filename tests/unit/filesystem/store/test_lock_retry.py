"""Transient flock failures retry briefly; sustained contention stays BUSY."""

from __future__ import annotations

import fcntl
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.filesystem import locks as locks_mod


def _fd(tmp_path) -> tuple[int, Any]:
    handle = (tmp_path / "lock").open("a+b")
    return handle.fileno(), handle  # keep the handle alive so the fd stays open


def test_lock_file_recovers_after_transient_blockingioerror(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real_flock = fcntl.flock

    def _flaky(fd: int, op: int) -> None:
        calls.append(fd)
        if len(calls) < 3:
            raise BlockingIOError(11, "transient")
        real_flock(fd, op)

    fd, handle = _fd(tmp_path)
    monkeypatch.setattr(locks_mod, "_FLOCK_RETRY_DELAY_S", 0)
    monkeypatch.setattr(fcntl, "flock", _flaky)
    locks_mod.lock_file(fd)
    assert len(calls) == 3
    handle.close()


def test_lock_file_raises_busy_after_the_retry_budget(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []

    def _always_block(fd: int, op: int) -> None:
        calls.append((fd, op))
        raise BlockingIOError(11, "held")

    fd, handle = _fd(tmp_path)
    monkeypatch.setattr(locks_mod, "_FLOCK_RETRY_DELAY_S", 0)
    monkeypatch.setattr(fcntl, "flock", _always_block)
    with pytest.raises(GofileError) as excinfo:
        locks_mod.lock_file(fd)
    assert excinfo.value.code == "BUSY"
    assert len(calls) == locks_mod._FLOCK_ATTEMPTS
    handle.close()
