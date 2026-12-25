"""Hardening: extraction budget, clean member paths, safe permissions."""

from __future__ import annotations

import io
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.extraction_hardening import (
    ExtractionBudget,
    _open_dirfd,
    clean_member_path,
    extract_regular_file,
    safe_permissions,
)


def test_hardening_budget_paths_and_extraction(tmp_path: Path) -> None:
    budget = ExtractionBudget(max_bytes=10, max_files=2)
    budget.reserve(5)
    budget.reserve(5)
    with pytest.raises(GofileError):
        budget.reserve(1, count_file=False)
    budget2 = ExtractionBudget(max_bytes=10, max_files=1)
    budget2.reserve(0)
    with pytest.raises(GofileError):
        budget2.reserve(0)
    with pytest.raises(GofileError):
        ExtractionBudget(max_bytes=0)
    with pytest.raises(GofileError):
        ExtractionBudget(max_files=0)
    with pytest.raises(GofileError):
        budget.reserve(-1)
    assert clean_member_path("a/b") == ("a", "b")
    assert clean_member_path("./a//b") == ("a", "b")
    for name in ("", "/", "..\\evil", "a/../../b", "bad\x00name"):
        with pytest.raises(GofileError):
            clean_member_path(name)
    target = extract_regular_file(
        io.BytesIO(b"payload"), tmp_path / "extract", "dir/file", budget=ExtractionBudget()
    )
    assert target.read_bytes() == b"payload"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(GofileError):
        extract_regular_file(
            io.BytesIO(b"x"), tmp_path / "extract", "dir/file", budget=ExtractionBudget()
        )
    link_root = tmp_path / "linkroot"
    link_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (link_root / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), link_root, "link/file", budget=ExtractionBudget())
    (tmp_path / "extract" / "dir" / "file").chmod(0o644)
    (tmp_path / "extract" / "dir").chmod(0o755)
    changed = safe_permissions(tmp_path / "extract")
    assert changed == {"files": 1, "directories": 1}
    assert safe_permissions(tmp_path / "extract") == {"files": 0, "directories": 0}
    (tmp_path / "extract" / "link").symlink_to(target)
    assert safe_permissions(tmp_path / "extract")["files"] == 0


def test_hardening_dirfd_and_portable_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(OSError):
        _open_dirfd(tmp_path, ["missing"])
    real_open = os.open

    def stage_fails(file: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        if dir_fd is not None:
            raise OSError("simulated stage failure")
        return real_open(file, flags, mode)

    monkeypatch.setattr("gofile_tool.extraction_hardening.os.open", stage_fails)
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, "file", budget=ExtractionBudget())
    monkeypatch.undo()
    monkeypatch.setattr(
        "gofile_tool.extraction_hardening.os.link",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("simulated publish failure")),
    )
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, "file2", budget=ExtractionBudget())
    monkeypatch.undo()
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, ".", budget=ExtractionBudget())
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    from gofile_tool.extraction_hardening import safe_permissions

    assert safe_permissions(tmp_path)["files"] == 0

    class FakeOS:
        name = "nt"
        O_NOFOLLOW = 0
        O_WRONLY = os.O_WRONLY
        O_CREAT = os.O_CREAT
        O_EXCL = os.O_EXCL
        O_RDONLY = os.O_RDONLY

        def __getattr__(self, name: str) -> Any:
            return getattr(os, name)

    root = tmp_path / "portable"
    root.mkdir()
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    target = extract_regular_file(
        io.BytesIO(b"portable"), root, "a/b/file", budget=ExtractionBudget()
    )
    assert target.read_bytes() == b"portable"
    monkeypatch.undo()
    root2 = tmp_path / "portable2"
    root2.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root2 / "link").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root2, "link/file", budget=ExtractionBudget())
    monkeypatch.undo()
    root3 = tmp_path / "portable3"
    root3.mkdir()
    link = root3 / "file"
    link.symlink_to(tmp_path / "target")
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root3, "file", budget=ExtractionBudget())
    monkeypatch.undo()

    root4 = tmp_path / "portable4"
    root4.mkdir()
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    monkeypatch.setattr(
        "gofile_tool.extraction_hardening.link_noreplace",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("publish")),
    )
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root4, "file", budget=ExtractionBudget())
    monkeypatch.undo()
    root5 = tmp_path / "portable5"
    root5.mkdir()
    (root5 / "file").write_bytes(b"existing")
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root5, "file", budget=ExtractionBudget())


def test_extract_regular_file_without_os_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A build without hard links publishes through the reserved-name fallback."""

    class PortableOS:
        name = "nt"

        def __getattr__(self, name: str) -> Any:
            return getattr(os, name)

    monkeypatch.delattr(os, "link")
    target = extract_regular_file(
        io.BytesIO(b"payload"), tmp_path / "dirfd", "dir/file", budget=ExtractionBudget()
    )
    assert target.read_bytes() == b"payload"
    assert list((tmp_path / "dirfd").rglob("*.part")) == []
    with pytest.raises(GofileError):
        extract_regular_file(
            io.BytesIO(b"x"), tmp_path / "dirfd", "dir/file", budget=ExtractionBudget()
        )

    monkeypatch.setattr("gofile_tool.extraction_hardening.os", PortableOS())
    portable = extract_regular_file(
        io.BytesIO(b"portable"), tmp_path / "portable", "a/file", budget=ExtractionBudget()
    )
    assert portable.read_bytes() == b"portable"
    assert list((tmp_path / "portable").rglob("*.part")) == []
    with pytest.raises(GofileError):
        extract_regular_file(
            io.BytesIO(b"x"), tmp_path / "portable", "a/file", budget=ExtractionBudget()
        )
    monkeypatch.undo()
