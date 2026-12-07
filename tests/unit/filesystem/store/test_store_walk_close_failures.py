"""Faults during the anchored directory walk must not double-close descriptors."""

import os

import pytest

from gofile_tool.filesystem import store as module


@pytest.mark.skipif(not module.ANCHORED, reason="requires POSIX anchored directory walk")
@pytest.mark.parametrize("released", [False, True])
@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_walk_close_failure_does_not_retry_and_closes_new_descriptor(
    tmp_path, monkeypatch, released, cleanup_fails
):
    store = module.SafeStore(tmp_path, {"name": "file"})
    original_open, original_close, original_fstat = os.open, os.close, os.fstat
    opened, calls = [], []

    def track_open(*args, **kwargs):
        fd = original_open(*args, **kwargs)
        opened.append(fd)
        return fd

    def injected_close(fd):
        calls.append(fd)
        if opened and fd == opened[0]:
            if released:
                original_close(fd)
            raise OSError("first walk close failed")
        if len(opened) > 1 and fd == opened[1] and cleanup_fails:
            raise OSError("cleanup close failed")
        original_close(fd)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "open", track_open)
            patch.setattr(os, "close", injected_close)
            with pytest.raises(OSError, match="first walk close failed"):
                store.__enter__()
        assert len(opened) == 2
        assert calls == opened
        if not cleanup_fails:
            with pytest.raises(OSError):
                original_fstat(opened[1])
    finally:
        for fd in opened:
            try:
                original_fstat(fd)
            except OSError:
                pass
            else:
                original_close(fd)
