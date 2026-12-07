"""Descriptor cleanup must not retry an ambiguously closed descriptor."""

import os

import pytest

from gofile_tool.filesystem.store import SafeStore


@pytest.mark.parametrize("failed", ["lock", "directory", "both"])
@pytest.mark.parametrize("released", [False, True])
def test_close_attempts_both_descriptors_once_even_if_one_fails(
    tmp_path, monkeypatch, failed, released
):
    store = SafeStore(tmp_path, {"name": "file"})
    lock_fd = os.open(os.devnull, os.O_RDONLY)
    dir_fd = os.open(os.devnull, os.O_RDONLY)
    store.lock_fd, store.dir_fd = lock_fd, dir_fd
    original_close, original_fstat = os.close, os.fstat
    calls = []

    def injected_close(fd):
        calls.append(fd)
        should_fail = (
            failed == "both"
            or (failed == "lock" and fd == lock_fd)
            or (failed == "directory" and fd == dir_fd)
        )
        if should_fail:
            if released:
                original_close(fd)
            raise OSError(f"injected close error for {fd}")
        original_close(fd)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "close", injected_close)
            expected_fd = lock_fd if failed in ("lock", "both") else dir_fd
            with pytest.raises(OSError, match=f"injected close error for {expected_fd}"):
                store.close()
            assert calls == [lock_fd, dir_fd]
            assert store.lock_fd is None and store.dir_fd is None
            store.close()
            assert calls == [lock_fd, dir_fd]
    finally:
        for fd in (lock_fd, dir_fd):
            try:
                original_fstat(fd)
            except OSError:
                pass
            else:
                original_close(fd)
