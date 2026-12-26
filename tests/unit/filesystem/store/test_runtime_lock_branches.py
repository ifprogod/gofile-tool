"""Runtime lock branches: anchoring fallback, hostile temp dirs, leaf open and stat failures."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import gofile_tool.filesystem.store as store_mod
from gofile_tool import GofileError
from gofile_tool.filesystem.store import _open_runtime_lock, _runtime_lock_dir_fd, clean_idle_locks


def test_runtime_lock_helpers_fall_back_when_anchoring_is_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # filesystem/store.py branches:
    monkeypatch.setattr(store_mod.locks, "ANCHORED", False)
    monkeypatch.setattr(store_mod.store, "ANCHORED", False)
    assert _runtime_lock_dir_fd() is None
    assert _open_runtime_lock(os.stat(tmp_path), "leaf") is None
    assert clean_idle_locks(None)["removed"] == 0
    with pytest.raises(GofileError) as missing:
        clean_idle_locks(tmp_path / "nonexistent")
    assert missing.value.code == "NOT_FOUND"
    monkeypatch.undo()


def test_runtime_lock_and_idle_cleanup_reject_a_world_writable_temp_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # Bad permissions on runtime lock dir & OSError:
    bad_tmp = tmp_path / "badtmp"
    bad_tmp.mkdir()
    uid = os.getuid()
    bad_lock_dir = bad_tmp / f"gft-locks-{uid}"
    bad_lock_dir.mkdir(mode=0o777)
    os.chmod(bad_lock_dir, 0o777)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(bad_tmp))
    assert _runtime_lock_dir_fd() is None
    os.chmod(bad_lock_dir, 0o700)
    # Place a directory & symlink & busy lock inside runtime lock dir:
    (bad_lock_dir / "subdir.lock").mkdir()
    real_f = tmp_path / "real.txt"
    real_f.write_text("x", encoding="utf-8")
    (bad_lock_dir / "sym.lock").symlink_to(real_f)
    busy_lock = bad_lock_dir / "busy.lock"
    busy_lock.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        store_mod.locks,
        "lock_file",
        lambda fd: (_ for _ in ()).throw(GofileError("BUSY", "held")),
    )
    monkeypatch.setattr(
        store_mod.store,
        "lock_file",
        lambda fd: (_ for _ in ()).throw(GofileError("BUSY", "held")),
    )
    summary = clean_idle_locks(tmp_path)
    assert summary["busy"] == 1
    monkeypatch.undo()


def test_runtime_lock_dir_fd_is_none_when_the_directory_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # _runtime_lock_dir_fd OSError & _open_runtime_lock OSError / hardlinked lockfile:
    monkeypatch.setattr(os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    assert _runtime_lock_dir_fd() is None
    monkeypatch.undo()


def test_open_runtime_lock_falls_back_on_leaf_open_and_stat_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # Bad permissions on runtime lock dir & OSError:
    bad_tmp = tmp_path / "badtmp"
    bad_tmp.mkdir()
    uid = os.getuid()
    bad_lock_dir = bad_tmp / f"gft-locks-{uid}"
    bad_lock_dir.mkdir(mode=0o777)
    os.chmod(bad_lock_dir, 0o777)
    os.chmod(bad_lock_dir, 0o700)

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(bad_tmp))
    orig_open = os.open

    def fail_leaf_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        if dir_fd is not None:
            raise OSError("leaf fail")
        return orig_open(path, flags, mode)

    monkeypatch.setattr(os, "open", fail_leaf_open)
    assert _open_runtime_lock(os.stat(tmp_path), "x.bin") is None
    monkeypatch.undo()

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(bad_tmp))
    monkeypatch.setattr(
        os,
        "fstat",
        lambda fd: SimpleNamespace(
            st_mode=os.stat(bad_lock_dir).st_mode if fd == 0 else 0o100600,
            st_uid=uid,
            st_nlink=2,
        ),
    )
    # Hardlink check on leaf lock returns None:
    monkeypatch.undo()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(bad_tmp))
    real_fstat = os.fstat
    calls = {"n": 0}

    def fake_fstat(fd: int) -> Any:
        calls["n"] += 1
        st = real_fstat(fd)
        if calls["n"] == 2:
            return SimpleNamespace(st_mode=st.st_mode, st_uid=st.st_uid, st_nlink=2)
        return st

    monkeypatch.setattr(os, "fstat", fake_fstat)
    assert _open_runtime_lock(os.stat(tmp_path), "hardlinked.bin") is None
    monkeypatch.undo()


def test_clean_idle_locks_keeps_legacy_lock_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # clean_idle_locks os.open OSError:
    leg_dir = tmp_path / "leg"
    leg_dir.mkdir()
    (leg_dir / ".gft-lock-1").write_text("", encoding="utf-8")
    monkeypatch.setattr(store_mod.locks, "ANCHORED", False)
    monkeypatch.setattr(store_mod.store, "ANCHORED", False)
    monkeypatch.setattr(os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("cannot open")))
    assert clean_idle_locks(leg_dir)["removed"] == 0
    monkeypatch.undo()


def test_clean_idle_locks_without_a_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 3. clean_idle_locks when ANCHORED=True and runtime_dir does not exist:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "nonexistent_tmp"))
    assert clean_idle_locks(None)["removed"] == 0
    monkeypatch.undo()


def test_clean_idle_locks_rejects_a_symlinked_target(tmp_path: Path, monkeypatch) -> None:
    """A symlinked target is refused instead of being silently skipped."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    monkeypatch.setattr(store_mod.locks, "ANCHORED", False)
    monkeypatch.setattr(store_mod.store, "ANCHORED", False)
    with pytest.raises(GofileError) as refused:
        clean_idle_locks(link)
    assert refused.value.code == "NOT_FOUND"
