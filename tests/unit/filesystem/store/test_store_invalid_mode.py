"""Invalid fdopen modes must not allocate a leaf descriptor or create a file."""

import os

import pytest

from gofile_tool.filesystem.store import SafeStore


@pytest.mark.parametrize(
    "mode,exception",
    [
        ("", ValueError),
        ("+", ValueError),
        ("rr", ValueError),
        ("rw", ValueError),
        ("rbt", ValueError),
        ("rbz", ValueError),
        (None, TypeError),
        (b"rb", TypeError),
    ],
)
def test_invalid_mode_rejected_before_open(tmp_path, monkeypatch, mode, exception):
    with SafeStore(tmp_path, {"name": "file"}) as store:
        original_open = os.open
        opened = []

        def track_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            opened.append(fd)
            return fd

        with monkeypatch.context() as patch:
            patch.setattr(os, "open", track_open)
            try:
                with pytest.raises(exception):
                    store.open(mode=mode)
            finally:
                # Avoid leaking the descriptor during RED on the unfixed code.
                for fd in opened:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        assert not opened
        assert not (tmp_path / "file").exists()


@pytest.mark.parametrize("mode", ["r", "rt", "rb", "r+", "r+b", "rb+"])
def test_supported_fdopen_modes_are_preserved(tmp_path, mode):
    (tmp_path / "file").write_bytes(b"content")
    with SafeStore(tmp_path, {"name": "file"}) as store:
        with store.open(mode=mode) as file:
            assert file.read() == (b"content" if "b" in mode else "content")
