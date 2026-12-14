"""Archive extraction edges: helpers, dirfd errors, portable fallback."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive


def _simple_tar(path: Path, entries: list[tuple[str, bytes, int]]) -> Path:
    with tarfile.open(path, "w") as tf:
        for name, data, mode in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))
    return path


def test_archive_helper_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert archive._safe_extracted_mode(0o4755, directory=True) == 0o700
    with pytest.raises(GofileError, match="frame size"):
        archive._write_seekable_zstd_from_tar(
            tmp_path / "in.tar", tmp_path / "out.tar.zst", frame_size=1024
        )
    frames = [b"abcd", b"efgh"]
    assert list(archive._iter_exact_frames([b"", frames[0], b"", frames[1]], [4, 4])) == frames
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        list(archive._iter_exact_frames([b"abc"], [4]))


def test_archive_extraction_dirfd_error_edges(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o644)])
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a.txt").symlink_to(tmp_path / "outside")
    with pytest.raises(GofileError, match="Symlink target blocked"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    (dest / "a.txt").unlink()

    def fail_root(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if Path(path) == dest:
            raise OSError("no dirfd")
        return real_open(path, flags, *args, **kwargs)

    real_open = os.open
    monkeypatch.setattr(os, "open", fail_root)
    fallback_out = archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "fallback-root")
    assert fallback_out == ["a.txt"]
    monkeypatch.setattr(os, "open", real_open)

    nested = _simple_tar(tmp_path / "nested.tar", [("dir/a.txt", b"x", 0o644)])

    def fail_mkdir(path: Any, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if path == "dir":
            raise OSError("mkdir denied")
        return real_mkdir(path, mode, dir_fd=dir_fd)

    real_mkdir = os.mkdir
    monkeypatch.setattr(os, "mkdir", fail_mkdir)
    with pytest.raises(GofileError, match="Cannot create directory"):
        archive.SafeTarExtractor.extract_all(nested, tmp_path / "mkdir-denied")
    monkeypatch.setattr(os, "mkdir", real_mkdir)

    def fail_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == "a.txt":
            raise OSError("stat denied")
        return real_stat(path, *args, **kwargs)

    real_stat = os.stat
    monkeypatch.setattr(os, "stat", fail_stat)
    with pytest.raises(GofileError, match="Cannot inspect extraction target"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "stat-denied")
    monkeypatch.setattr(os, "stat", real_stat)

    overwrite_dir = tmp_path / "overwrite"
    overwrite_dir.mkdir()
    (overwrite_dir / "a.txt").write_bytes(b"old")

    def fail_rename(*args: Any, **kwargs: Any) -> None:
        raise OSError("rename denied")

    monkeypatch.setattr(os, "rename", fail_rename)
    with pytest.raises(GofileError, match="Cannot publish"):
        archive.SafeTarExtractor.extract_all(tar_path, overwrite_dir, overwrite=True)
    monkeypatch.setattr(os, "rename", os.rename)

    def link_exists(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(os, "link", link_exists)
    with pytest.raises(GofileError) as collision:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "link-race")
    assert collision.value.code == "COLLISION"
    monkeypatch.setattr(os, "link", os.link)

    def link_denied(*args: Any, **kwargs: Any) -> None:
        raise OSError("link denied")

    monkeypatch.setattr(os, "link", link_denied)
    with pytest.raises(GofileError, match="Cannot publish"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "link-denied")
    monkeypatch.setattr(os, "link", os.link)

    non_dir = tmp_path / "non-dir"
    non_dir.mkdir()
    (non_dir / "d").write_bytes(b"file")
    dir_tar = tmp_path / "dir.tar"
    with tarfile.open(dir_tar, "w"):
        pass
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("d")
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        tf.addfile(info)
    with pytest.raises(GofileError, match="Directory target is not a directory"):
        archive.SafeTarExtractor.extract_all(dir_tar, non_dir)

    def fail_file_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if str(path).startswith(".a.txt.gft-"):
            raise OSError("create denied")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fail_file_open)
    with pytest.raises(GofileError, match="Cannot create"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "create-denied")
    monkeypatch.setattr(os, "open", real_open)


def test_archive_extraction_fallback_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", False)
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o755)])
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a.txt").symlink_to(tmp_path / "outside")
    with pytest.raises(GofileError, match="Symlink target blocked"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    (dest / "a.txt").unlink()

    outside = tmp_path / "outside-dir"
    outside.mkdir()
    (dest / "escape").symlink_to(outside, target_is_directory=True)
    escape_tar = _simple_tar(tmp_path / "escape.tar", [("escape/pwn.txt", b"x", 0o644)])
    with pytest.raises(GofileError, match="escapes destination"):
        archive.SafeTarExtractor.extract_all(escape_tar, dest)
    (dest / "escape").unlink()

    dir_tar = tmp_path / "dir.tar"
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("sub")
        info.type = tarfile.DIRTYPE
        tf.addfile(info)
        info2 = tarfile.TarInfo("sub/a.txt")
        info2.size = 1
        info2.mode = 0o755
        tf.addfile(info2, io.BytesIO(b"x"))
    out = archive.SafeTarExtractor.extract_all(dir_tar, tmp_path / "dir-out")
    assert out == ["sub/a.txt"]

    collision_dir = tmp_path / "collision"
    collision_dir.mkdir()
    (collision_dir / "a.txt").write_bytes(b"old")
    with pytest.raises(GofileError) as collision:
        archive.SafeTarExtractor.extract_all(tar_path, collision_dir)
    assert collision.value.code == "COLLISION"

    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, member: None)
    with pytest.raises(GofileError, match="Unreadable tar member"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "unreadable")
    monkeypatch.undo()
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", False)

    replaced = archive.SafeTarExtractor.extract_all(tar_path, collision_dir, overwrite=True)
    assert replaced == ["a.txt"]
    assert (collision_dir / "a.txt").read_bytes() == b"x"

    original_link = os.link

    def link_exists(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(os, "link", link_exists)
    with pytest.raises(GofileError) as link_collision:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "fallback-race")
    assert link_collision.value.code == "COLLISION"
    monkeypatch.setattr(os, "link", original_link)


def test_archive_remaining_dirfd_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o644)])
    overwrite_dir = tmp_path / "overwrite-ok"
    overwrite_dir.mkdir()
    (overwrite_dir / "a.txt").write_bytes(b"old")
    assert archive.SafeTarExtractor.extract_all(tar_path, overwrite_dir, overwrite=True) == [
        "a.txt"
    ]
    assert (overwrite_dir / "a.txt").read_bytes() == b"x"

    target_root = tmp_path / "root-fail"
    target_root.mkdir()
    real_open = os.open

    def fail_root(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if Path(path) == target_root:
            raise OSError("no dirfd")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fail_root)
    assert archive.SafeTarExtractor.extract_all(tar_path, target_root) == ["a.txt"]
    monkeypatch.setattr(os, "open", real_open)

    existing_dir = tmp_path / "existing-dir"
    existing_dir.mkdir()
    (existing_dir / "sub").mkdir()
    dir_tar = tmp_path / "existing-dir.tar"
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("sub")
        info.type = tarfile.DIRTYPE
        tf.addfile(info)
    assert archive.SafeTarExtractor.extract_all(dir_tar, existing_dir) == []


def test_archive_extraction_without_os_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A build without hard links extracts through the reserved-name publication."""
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o755), ("dir/b.txt", b"y", 0o644)])
    monkeypatch.delattr(os, "link")

    dest = tmp_path / "dirfd"
    dest.mkdir()
    assert archive.SafeTarExtractor.extract_all(tar_path, dest) == ["a.txt", "dir/b.txt"]
    assert (dest / "a.txt").read_bytes() == b"x"
    assert (dest / "dir" / "b.txt").read_bytes() == b"y"
    assert list(dest.rglob("*.part")) == []
    with pytest.raises(GofileError) as collision:
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    assert collision.value.code == "COLLISION"
    assert list(dest.rglob("*.part")) == []

    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", False)
    portable = tmp_path / "portable"
    assert archive.SafeTarExtractor.extract_all(tar_path, portable) == ["a.txt", "dir/b.txt"]
    assert (portable / "a.txt").read_bytes() == b"x"
    assert (portable / "dir" / "b.txt").read_bytes() == b"y"
    assert list(portable.rglob("*.part")) == []
    with pytest.raises(GofileError) as portable_collision:
        archive.SafeTarExtractor.extract_all(tar_path, portable)
    assert portable_collision.value.code == "COLLISION"
    assert list(portable.rglob("*.part")) == []
