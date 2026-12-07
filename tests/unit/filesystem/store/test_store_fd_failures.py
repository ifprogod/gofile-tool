"""Descriptor ownership on setup failures, before ownership reaches a file object."""

import os

import pytest

from gofile_tool.filesystem import store as module


@pytest.mark.parametrize("operation,mode", [("fstat", "rb"), ("ftruncate", "wb"), ("lseek", "ab")])
def test_store_closes_leaf_descriptor_when_setup_fails(tmp_path, monkeypatch, operation, mode):
    (tmp_path / "file").write_bytes(b"original")
    with module.SafeStore(tmp_path, {"name": "file"}) as store:
        original_open, original_fstat = os.open, os.fstat
        opened = []

        def track_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            opened.append(fd)
            return fd

        def failure(*args, **kwargs):
            raise OSError("injected descriptor setup failure")

        with monkeypatch.context() as patch:
            patch.setattr(module.os, "open", track_open)
            patch.setattr(module.os, operation, failure)
            with pytest.raises(OSError, match="injected descriptor setup failure"):
                store.open(mode=mode)
        assert len(opened) == 1
        fd = opened[0]
        try:
            with pytest.raises(OSError):
                original_fstat(fd)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


@pytest.mark.parametrize("released", [False, True])
def test_setup_failure_preserved_when_close_fails(tmp_path, monkeypatch, released):
    with module.SafeStore(tmp_path, {"name": "file"}) as store:
        original_open, original_close, original_fstat = os.open, os.close, os.fstat
        opened, close_calls = [], []

        def track_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            opened.append(fd)
            return fd

        def failure(*args, **kwargs):
            raise OSError("injected truncate failure")

        def close_failure(fd):
            close_calls.append(fd)
            if released:
                original_close(fd)
            raise OSError("injected close failure")

        with monkeypatch.context() as patch:
            patch.setattr(module.os, "open", track_open)
            patch.setattr(module.os, "ftruncate", failure)
            patch.setattr(module.os, "close", close_failure)
            with pytest.raises(OSError, match="injected truncate failure"):
                store.open(mode="wb")
        assert close_calls == opened and len(opened) == 1
        if released:
            with pytest.raises(OSError):
                original_fstat(opened[0])
        else:
            original_fstat(opened[0])
            original_close(opened[0])
