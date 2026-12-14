"""Storage base validation, atomic publish, and the local backend roundtrip."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.storage import base
from gofile_tool.storage.base import (
    StoragePlugin,
    atomic_publish,
    clean_key,
    regular_source,
    sha256_file,
    temporary_sibling,
)
from gofile_tool.storage.local import LocalStorage


def test_storage_base_validation_and_atomic_publish(tmp_path: Path) -> None:
    assert clean_key("a/b/c.txt") == "a/b/c.txt"
    assert clean_key("a\\b") == "a/b"
    assert clean_key("./a//b") == "a/b"
    for key in ("", "/abs", "..\\evil", "a/../../b", "bad\x00key"):
        with pytest.raises(GofileError):
            clean_key(key)
    with pytest.raises(GofileError):
        clean_key("/")
    first = tmp_path / "a"
    first.write_text("a")
    digest = sha256_file(first)
    assert len(digest) == 64
    dst = tmp_path / "dest"
    tmp = tmp_path / "tmp"
    tmp.write_text("payload")
    atomic_publish(tmp, dst)
    assert dst.read_text() == "payload"
    tmp.write_text("new")
    atomic_publish(tmp, dst, overwrite=True)
    assert dst.read_text() == "new"
    tmp.write_text("again")
    with pytest.raises(GofileError):
        atomic_publish(tmp, dst)
    tmp.unlink()
    link = tmp_path / "link"
    link.symlink_to(first)
    tmp.write_text("x")
    with pytest.raises(GofileError):
        atomic_publish(tmp, link)
    assert tmp.exists()


def test_local_storage_roundtrip_and_protections(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    assert isinstance(storage, StoragePlugin)
    src = tmp_path / "src"
    src.write_bytes(b"data" * 10)
    result = storage.upload(src, "dir/file.bin")
    assert result["ok"] and result["size"] == 40
    assert storage.exists("dir/file.bin")
    assert storage.list() == ["dir/file.bin"]
    assert storage.list("dir/file.bin") == ["dir/file.bin"]
    assert storage.list("missing") == []
    out = tmp_path / "out"
    assert storage.download("dir/file.bin", out)["sha256"] == sha256_file(out)
    assert out.read_bytes() == src.read_bytes()
    with pytest.raises(GofileError):
        storage.upload(src, "../escape")
    with pytest.raises(GofileError):
        storage.download("missing", tmp_path / "x")
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    with pytest.raises(GofileError):
        storage.upload(tmp_path, "x")
    nested = storage.root / "nested"
    nested.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (nested / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(GofileError):
        storage.upload(src, "nested/link/object")
    assert not storage.exists("nested/link/object")
    storage.delete("dir/file.bin")
    assert not storage.exists("dir/file.bin")
    storage.delete("dir/file.bin")
    directory_key = "adir"
    (storage.root / directory_key).mkdir()
    with pytest.raises(GofileError):
        storage.delete(directory_key)
    link_file = storage.root / "linkfile"
    link_file.symlink_to(src)
    assert storage.list() == []
    with pytest.raises(GofileError):
        storage.download("linkfile", tmp_path / "x")
    assert not storage.exists("linkfile")


def test_storage_clean_key_dot_and_empty() -> None:
    with pytest.raises(GofileError):
        clean_key(".")
    with pytest.raises(GofileError):
        clean_key("a/../b")
    with pytest.raises(GofileError):
        base.clean_key("../x")


def test_storage_helpers_reject_symlinks_and_randomize_temporaries(tmp_path: Path) -> None:
    first = temporary_sibling(tmp_path / "a.tar")
    second = temporary_sibling(tmp_path / "a.tar")
    assert first.name.startswith(".a.tar.") and first.name.endswith(".part")
    assert first != second and first.parent == tmp_path
    regular = tmp_path / "f.bin"
    regular.write_bytes(b"x")
    assert regular_source(regular) == regular
    link = tmp_path / "link.bin"
    link.symlink_to(regular)
    for bad in (link, tmp_path / "missing.bin", tmp_path):
        with pytest.raises(GofileError) as caught:
            regular_source(bad)
        assert caught.value.code == "INVALID_INPUT"


def test_atomic_publish_without_os_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A build without hard links publishes through the reserved-name fallback."""
    monkeypatch.delattr(os, "link")
    tmp = tmp_path / "tmp"
    tmp.write_text("payload")
    dst = tmp_path / "dest"
    atomic_publish(tmp, dst)
    assert dst.read_text() == "payload"
    assert not tmp.exists()
    tmp.write_text("again")
    with pytest.raises(GofileError):
        atomic_publish(tmp, dst)
    assert dst.read_text() == "payload"
