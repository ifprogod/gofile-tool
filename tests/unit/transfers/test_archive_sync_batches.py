"""Tar extraction syncs members in batches and removes every temporary file of a failed batch."""

from __future__ import annotations

import errno
import io
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive
from gofile_tool.transfers.archive import sync_batch

BATCH = archive.tar_object.FSYNC_BATCH_MEMBERS


def _tar(path: Path, names: list[str]) -> Path:
    """Write an uncompressed tar whose members contain their own names."""
    with tarfile.open(path, "w") as tf:
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = len(name)
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(name.encode()))
    return path


def _files(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.rglob("*") if p.is_file())


def _record_sync_events(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    """Record `fsync` and system `sync` calls in `events` while still performing them."""
    real_fsync, real_sync = os.fsync, os.sync

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def record_sync() -> None:
        events.append("sync")
        real_sync()

    monkeypatch.setattr(os, "fsync", record_fsync)
    monkeypatch.setattr(os, "sync", record_sync)


@pytest.mark.parametrize("dirfd", [True, False])
def test_members_are_synced_in_batches_before_they_are_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dirfd: bool
) -> None:
    names = [f"f{index:03d}.txt" for index in range(2 * BATCH + 22)]
    tar_path = _tar(tmp_path / "many.tar", names)
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", dirfd)
    monkeypatch.setattr(sync_batch, "_SYSTEM_SYNC", False)
    events: list[str] = []
    synced: set[int] = set()
    real_fsync, real_link = os.fsync, os.link

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        synced.add(os.fstat(fd).st_ino)
        real_fsync(fd)

    def record_link(src: Any, dst: Any, **kwargs: Any) -> None:
        if "src_dir_fd" in kwargs:
            inode = os.stat(src, dir_fd=kwargs["src_dir_fd"], follow_symlinks=False).st_ino
        else:
            inode = os.stat(src, follow_symlinks=False).st_ino
        assert inode in synced, "a member was published before its data was synced"
        events.append("publish")
        real_link(src, dst, **kwargs)

    monkeypatch.setattr(os, "fsync", record_fsync)
    monkeypatch.setattr(os, "link", record_link)
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    batch = ["fsync"] * BATCH + ["publish"] * BATCH
    assert events == batch + batch + ["fsync"] * 22 + ["publish"] * 22
    assert _files(out) == names
    assert all((out / name).read_bytes() == name.encode() for name in names)


@pytest.mark.parametrize("dirfd", [True, False])
def test_failed_member_removes_the_unpublished_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dirfd: bool
) -> None:
    tar_path = _tar(tmp_path / "three.tar", ["a.txt", "b.txt", "c.txt"])
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", dirfd)
    real_extract = tarfile.TarFile.extractfile

    def extract(self: tarfile.TarFile, member: tarfile.TarInfo) -> Any:
        if member.name == "c.txt":
            return io.BytesIO(b"more bytes than the header declares")
        return real_extract(self, member)

    monkeypatch.setattr(tarfile.TarFile, "extractfile", extract)
    out = tmp_path / "out"
    with pytest.raises(GofileError, match="exceeded header size"):
        archive.SafeTarExtractor.extract_all(tar_path, out)
    assert _files(out) == []


@pytest.mark.parametrize("dirfd", [True, False])
def test_collision_at_publish_leaves_no_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dirfd: bool
) -> None:
    tar_path = _tar(tmp_path / "two.tar", ["a.txt", "b.txt"])
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", dirfd)
    out = tmp_path / "out"
    out.mkdir()
    (out / "b.txt").write_bytes(b"old")
    with pytest.raises(GofileError) as error:
        archive.SafeTarExtractor.extract_all(tar_path, out)
    assert error.value.code == "COLLISION"
    # The dirfd path detects the collision while publishing the batch, so its first member is
    # already in place; the portable path checks before writing and publishes nothing.
    assert _files(out) == (["a.txt", "b.txt"] if dirfd else ["b.txt"])
    assert (out / "b.txt").read_bytes() == b"old"


def test_sync_failure_discards_the_whole_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tar_path = _tar(tmp_path / "two.tar", ["a.txt", "b.txt"])
    monkeypatch.setattr(sync_batch, "_SYSTEM_SYNC", False)
    real_fsync = os.fsync
    seen: list[int] = []

    def failing_fsync(fd: int) -> None:
        seen.append(fd)
        if len(seen) == 2:
            raise OSError("disk")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", failing_fsync)
    out = tmp_path / "out"
    with pytest.raises(OSError, match="disk"):
        archive.SafeTarExtractor.extract_all(tar_path, out)
    assert _files(out) == []


def test_descriptor_limit_on_a_temporary_file_publishes_the_batch_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"f{index:03d}.txt" for index in range(2 * BATCH)]
    tar_path = _tar(tmp_path / "many.tar", names)
    monkeypatch.setattr(sync_batch, "_SYSTEM_SYNC", False)
    events: list[str] = []
    real_open, real_fsync, real_link = os.open, os.fsync, os.link
    created = {"count": 0}

    def limited_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        if flags & os.O_CREAT:
            created["count"] += 1
            if created["count"] == BATCH:
                raise OSError(errno.EMFILE, "Too many open files")
        return real_open(path, flags, mode, dir_fd=dir_fd)

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def record_link(src: Any, dst: Any, **kwargs: Any) -> None:
        events.append("publish")
        real_link(src, dst, **kwargs)

    monkeypatch.setattr(os, "open", limited_open)
    monkeypatch.setattr(os, "fsync", record_fsync)
    monkeypatch.setattr(os, "link", record_link)
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    assert created["count"] == 2 * BATCH + 1  # one failed attempt, then the retry
    # The batch that was still open when the limit was hit is published before the retry.
    early = ["fsync"] * (BATCH - 1) + ["publish"] * (BATCH - 1)
    full = ["fsync"] * BATCH + ["publish"] * BATCH
    assert events == early + full + ["fsync", "publish"]
    assert _files(out) == names


def test_descriptor_limit_on_a_directory_publishes_the_batch_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = ["a.txt", "b.txt", "c.txt", "sub/d.txt"]
    tar_path = _tar(tmp_path / "sub.tar", names)
    monkeypatch.setattr(sync_batch, "_SYSTEM_SYNC", False)
    events: list[str] = []
    real_open, real_fsync, real_link, real_mkdir = os.open, os.fsync, os.link, os.mkdir
    directories = {"count": 0}
    started = {"extracting": False}

    def mark_started(path: Any, mode: int = 0o777, *, dir_fd: Any = None) -> None:
        if dir_fd is not None:
            started["extracting"] = True
        real_mkdir(path, mode, dir_fd=dir_fd)

    def limited_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        # Only the extractor opens a directory relative to a pinned parent descriptor.
        if started["extracting"] and dir_fd is not None and flags & getattr(os, "O_DIRECTORY", 0):
            directories["count"] += 1
            if directories["count"] == 1:
                raise OSError(errno.EMFILE, "Too many open files")
        return real_open(path, flags, mode, dir_fd=dir_fd)

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def record_link(src: Any, dst: Any, **kwargs: Any) -> None:
        events.append("publish")
        real_link(src, dst, **kwargs)

    monkeypatch.setattr(os, "open", limited_open)
    monkeypatch.setattr(os, "mkdir", mark_started)
    monkeypatch.setattr(os, "fsync", record_fsync)
    monkeypatch.setattr(os, "link", record_link)
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    assert directories["count"] == 2  # the failed attempt, then the retry
    assert events == ["fsync"] * 3 + ["publish"] * 3 + ["fsync", "publish"]
    assert _files(out) == ["a.txt", "b.txt", "c.txt", "d.txt"]


def _fake_clock(
    monkeypatch: pytest.MonkeyPatch,
    events: list[str],
    *,
    fsync_seconds: float,
    sync_seconds: list[float],
) -> None:
    """Drive the batch-sync decision with a clock that only the recorded syncs advance.

    `sync_seconds` gives the cost of each system sync in turn; the last value repeats.
    """
    now = {"seconds": 0.0, "syncs": 0}
    real_fsync, real_link = os.fsync, os.link

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        now["seconds"] += fsync_seconds
        real_fsync(fd)

    def record_sync() -> None:
        events.append("sync")
        index = min(now["syncs"], len(sync_seconds) - 1)
        now["syncs"] += 1
        now["seconds"] += sync_seconds[index]

    def record_link(src: Any, dst: Any, **kwargs: Any) -> None:
        events.append("publish")
        real_link(src, dst, **kwargs)

    monkeypatch.setattr(sync_batch, "_SYSTEM_SYNC", True)
    monkeypatch.setattr(sync_batch, "time", SimpleNamespace(monotonic=lambda: now["seconds"]))
    monkeypatch.setattr(os, "fsync", record_fsync)
    monkeypatch.setattr(os, "sync", record_sync)
    monkeypatch.setattr(os, "link", record_link)


def test_large_archive_keeps_a_system_sync_that_is_cheaper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"f{index:03d}.txt" for index in range(3 * BATCH + 1)]
    tar_path = _tar(tmp_path / "many.tar", names)
    events: list[str] = []
    _fake_clock(monkeypatch, events, fsync_seconds=1.0, sync_seconds=[10.0])
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    first = ["fsync"] * BATCH + ["publish"] * BATCH
    probed = ["sync", "sync"] + ["publish"] * BATCH
    kept = ["sync"] + ["publish"] * BATCH
    # A batch of one never triggers a system sync, whatever the measured cost was.
    last = ["fsync", "publish"]
    assert events == first + probed + kept + last
    assert _files(out) == names


def test_large_archive_drops_a_system_sync_that_is_slower(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"f{index:03d}.txt" for index in range(2 * BATCH + 22)]
    tar_path = _tar(tmp_path / "many.tar", names)
    events: list[str] = []
    _fake_clock(monkeypatch, events, fsync_seconds=1.0, sync_seconds=[10_000.0])
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    batch = ["fsync"] * BATCH + ["publish"] * BATCH
    probed = ["sync", "sync"] + ["publish"] * BATCH
    assert events == batch + probed + ["fsync"] * 22 + ["publish"] * 22
    assert _files(out) == names


def test_system_sync_that_slows_down_later_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"f{index:03d}.txt" for index in range(3 * BATCH + 22)]
    tar_path = _tar(tmp_path / "many.tar", names)
    events: list[str] = []
    # The probe sees two cheap syncs; the next batch meets a busy system.
    _fake_clock(monkeypatch, events, fsync_seconds=1.0, sync_seconds=[10.0, 10.0, 10_000.0])
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    batch = ["fsync"] * BATCH + ["publish"] * BATCH
    probed = ["sync", "sync"] + ["publish"] * BATCH
    slowed = ["sync"] + ["publish"] * BATCH
    assert events == batch + probed + slowed + ["fsync"] * 22 + ["publish"] * 22
    assert _files(out) == names


def test_small_archive_never_syncs_the_system(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = ["a.txt", "b.txt"]
    tar_path = _tar(tmp_path / "two.tar", names)
    events: list[str] = []
    _record_sync_events(monkeypatch, events)
    out = tmp_path / "out"
    assert archive.SafeTarExtractor.extract_all(tar_path, out) == names
    assert events == ["fsync", "fsync"]
    assert _files(out) == names
