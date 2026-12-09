"""Portable adapter and concurrent path substitution fault boundaries."""

import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.filesystem import paths, store


def test_reject_invalid_parts_and_legacy_path(tmp_path):
    with pytest.raises(GofileError):
        paths.safe_destination(tmp_path, {"name": "file", "_parts": "not-list"})
    assert (
        paths.safe_destination(tmp_path, {"name": "file", "_path": "nested/child"})
        == tmp_path / "nested/child/file"
    )
    with pytest.raises(GofileError):
        paths.trusted_download_url(None)


@pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX symlink race contract; portable adapters are tested separately",
)
def test_partial_symlink_rejected(tmp_path):
    (tmp_path / "file.part").symlink_to(tmp_path / "outside")
    with pytest.raises(GofileError):
        paths.safe_destination(tmp_path, {"name": "file"})


@pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX symlink race contract; portable adapters are tested separately",
)
def test_containment_rechecks_path_after_static_checks(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (root / "inner").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    original = Path.resolve

    def resolve(path, *args, **kwargs):
        if path == root / "inner/file":
            (root / "inner").rename(root / "original")
            (root / "inner").symlink_to(outside, target_is_directory=True)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(GofileError, match="escapes"):
        paths.safe_destination(root, {"name": "file", "_parts": ["inner"]})


def test_portable_store_write_manifest_and_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(store.locks, "ANCHORED", False)
    monkeypatch.setattr(store.store, "ANCHORED", False)
    with store.SafeStore(tmp_path, {"name": "file"}) as storage:
        storage.write_manifest({"id": "file"})
        with storage.open(".part", "wb") as stream:
            stream.write(b"data")
        storage.commit()
    assert (tmp_path / "file").read_bytes() == b"data"


@pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX symlink race contract; portable adapters are tested separately",
)
def test_portable_leaf_symlink_after_enter(tmp_path, monkeypatch):
    monkeypatch.setattr(store.locks, "ANCHORED", False)
    monkeypatch.setattr(store.store, "ANCHORED", False)
    with store.SafeStore(tmp_path, {"name": "file"}) as storage:
        (tmp_path / "file.part").symlink_to(tmp_path / "outside")
        with pytest.raises(GofileError):
            storage.open(".part", "wb")


def test_manifest_temp_cleanup_when_replace_fails(tmp_path, monkeypatch):
    with store.SafeStore(tmp_path, {"name": "file"}) as storage:
        monkeypatch.setattr(store.os, "replace", Mock(side_effect=OSError("replace failed")))
        with pytest.raises(OSError):
            storage.write_manifest({"id": "file"})
    assert not list(tmp_path.glob("file.manifest-*"))
