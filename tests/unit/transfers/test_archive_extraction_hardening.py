"""Tar extraction hardening: limits, duplicates, fallback, symlink swap, path fuzzing."""

from __future__ import annotations

import io
import os
import stat
import tarfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive

POSIX = os.name == "posix"


def _make_tar(path: Path, members: list[tuple[tarfile.TarInfo, bytes]]) -> Path:
    with tarfile.open(path, "w") as tf:
        for info, data in members:
            tf.addfile(info, io.BytesIO(data) if info.isfile() else None)
    return path


def test_extraction_limits_and_safe_modes(tmp_path: Path) -> None:
    file_info = tarfile.TarInfo("bin/run.sh")
    file_info.size = 3
    file_info.mode = 0o4755
    data_info = tarfile.TarInfo("data.txt")
    data_info.size = 4
    data_info.mode = 0o666
    tar_path = _make_tar(
        tmp_path / "modes.tar",
        [(file_info, b"abc"), (data_info, b"data")],
    )
    out = tmp_path / "out"
    archive.SafeTarExtractor.extract_all(tar_path, out)
    if POSIX:
        assert stat.S_IMODE((out / "bin/run.sh").stat().st_mode) == 0o700
        assert stat.S_IMODE((out / "data.txt").stat().st_mode) == 0o600
        assert stat.S_IMODE((out / "bin").stat().st_mode) == 0o700

    with pytest.raises(GofileError) as member_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "m", max_members=1)
    assert member_limit.value.code == "LIMIT_EXCEEDED"
    with pytest.raises(GofileError) as file_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "f", max_member_bytes=2)
    assert file_limit.value.code == "LIMIT_EXCEEDED"
    with pytest.raises(GofileError) as total_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "t", max_total_bytes=5)
    assert total_limit.value.code == "LIMIT_EXCEEDED"


def test_extraction_rejects_duplicate_members(tmp_path: Path) -> None:
    info1 = tarfile.TarInfo("same.txt")
    info1.size = 1
    info2 = tarfile.TarInfo("same.txt")
    info2.size = 1
    tar_path = _make_tar(tmp_path / "dup.tar", [(info1, b"a"), (info2, b"b")])
    with pytest.raises(GofileError, match="Duplicate tar member"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "dup-out")


def test_extraction_portable_fallback_and_interrupted_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = tarfile.TarInfo("a.txt")
    info.size = 1
    info.mode = 0o755
    tar_path = _make_tar(tmp_path / "one.tar", [(info, b"x")])
    monkeypatch.setattr(archive.tar_object, "_DIRFD_SUPPORTED", False)
    out = tmp_path / "fallback"
    result = archive.SafeTarExtractor.extract_all(tar_path, out)
    assert result == ["a.txt"]
    assert (out / "a.txt").read_bytes() == b"x"
    if POSIX:
        assert stat.S_IMODE((out / "a.txt").stat().st_mode) == 0o700

    def broken_extract(self: tarfile.TarFile, member: tarfile.TarInfo) -> Any:
        return io.BytesIO(b"too many bytes")

    monkeypatch.setattr(tarfile.TarFile, "extractfile", broken_extract)
    broken_out = tmp_path / "broken"
    with pytest.raises(GofileError, match="exceeded header size"):
        archive.SafeTarExtractor.extract_all(tar_path, broken_out)
    leftovers = [p for p in broken_out.rglob("*") if p.is_file()]
    assert leftovers == []


@pytest.mark.skipif(not POSIX, reason="POSIX symlink semantics")
def test_dirfd_extraction_blocks_symlink_swap_target(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "link").symlink_to(outside, target_is_directory=True)
    info = tarfile.TarInfo("link/pwned.txt")
    info.size = 1
    tar_path = _make_tar(tmp_path / "escape.tar", [(info, b"x")])
    with pytest.raises(GofileError, match="Symlink or non-directory"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    assert list(outside.iterdir()) == []


@given(st.text(max_size=160))
def test_fuzz_safe_tar_member_rel_never_escapes(name: str) -> None:
    try:
        rel = archive._safe_tar_member_rel(name)
    except GofileError:
        return
    assert not rel.is_absolute()
    assert ".." not in rel.parts
