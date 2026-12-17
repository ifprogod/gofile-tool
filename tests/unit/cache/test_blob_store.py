"""Content-addressed blob cache: put/lookup/copy, LRU quota, and safety rails."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from gofile_tool.cache import DEFAULT_MAX_BLOB_CACHE_BYTES, BlobStore, cache_root
from gofile_tool.errors import GofileError


def _store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, max_bytes: int | None = None
) -> BlobStore:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("GFT_CACHE_MAX_BYTES", raising=False)
    return BlobStore(max_bytes=max_bytes)


def test_put_lookup_copy_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "payload.bin"
    src.write_bytes(b"blob-bytes" * 50)
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src, source_id="file-abc")
        assert len(sha) == 64
        assert store.lookup_source("file-abc") == sha
        assert store.has_blob(sha)
        blob = store.blob_path(sha)
        assert stat.S_IMODE(os.stat(blob).st_mode) == 0o600
        out = tmp_path / "restored.bin"
        written = store.copy_to(sha, out)
        assert written == src.stat().st_size
        assert out.read_bytes() == src.read_bytes()
        stats = store.stats()
        assert stats["blobs"] == 1 and stats["bytes"] == src.stat().st_size
        assert stats["sources"] == 1 and stats["max_bytes"] == DEFAULT_MAX_BLOB_CACHE_BYTES


def test_lookup_missing_and_bad_digest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _store(tmp_path, monkeypatch) as store:
        assert store.lookup_source("nope") is None
        assert not store.has_blob("ab" * 32)
        with pytest.raises(GofileError, match="SHA-256"):
            store.blob_path("not-a-digest")
        with pytest.raises(GofileError, match="not in the cache"):
            store.copy_to("cd" * 32, tmp_path / "out.bin")


def test_source_binding_tracks_content_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = tmp_path / "a.bin"
    first.write_bytes(b"version one")
    second = tmp_path / "b.bin"
    second.write_bytes(b"version two")
    with _store(tmp_path, monkeypatch) as store:
        sha1 = store.put_file(first, source_id="same-id")
        sha2 = store.put_file(second, source_id="same-id")
        assert sha1 != sha2
        assert store.lookup_source("same-id") == sha2


def test_lru_eviction_respects_quota_and_protects_newest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _store(tmp_path, monkeypatch, max_bytes=150) as store:
        old = tmp_path / "old.bin"
        old.write_bytes(b"o" * 100)
        new = tmp_path / "new.bin"
        new.write_bytes(b"n" * 100)
        sha_old = store.put_file(old, source_id="old-id")
        sha_new = store.put_file(new, source_id="new-id")
        # The second insert blows the quota: the older blob goes, the newest stays.
        assert not store.has_blob(sha_old)
        assert store.has_blob(sha_new)
        assert store.lookup_source("old-id") is None
        stats = store.stats()
        assert stats["bytes"] == 100 and stats["blobs"] == 1


def test_purge_removes_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "p.bin"
    src.write_bytes(b"purge me")
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src, source_id="p-id")
        report = store.purge()
        assert report == {"removed": 1, "bytes": 8}
        assert not store.has_blob(sha)
        assert store.lookup_source("p-id") is None
        assert not store.blob_path(sha).exists()


def test_env_quota_override_and_rejects_garbage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("GFT_CACHE_MAX_BYTES", "1024")
    with BlobStore() as store:
        assert store.max_bytes == 1024
    monkeypatch.setenv("GFT_CACHE_MAX_BYTES", "nonsense")
    with pytest.raises(GofileError, match="integer"):
        BlobStore()
    monkeypatch.setenv("GFT_CACHE_MAX_BYTES", "-5")
    with pytest.raises(GofileError, match="positive"):
        BlobStore()


def test_symlink_root_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    with pytest.raises(GofileError, match="symlink"):
        BlobStore(root=link)


def test_cache_root_honors_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert cache_root() == tmp_path / "xdg" / "gofile-tool" / "blobs"


def test_rejects_non_positive_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    with pytest.raises(GofileError, match="positive"):
        BlobStore(max_bytes=0)


def test_index_open_failure_is_a_filesystem_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))

    def broken_connect(*args: object, **kwargs: object) -> object:
        raise sqlite3.OperationalError("no table space")

    monkeypatch.setattr(sqlite3, "connect", broken_connect)
    with pytest.raises(GofileError, match="index"):
        BlobStore()


def test_put_skips_copy_when_blob_present_and_cleans_up_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "twice.bin"
    src.write_bytes(b"same bytes twice")
    with _store(tmp_path, monkeypatch) as store:
        store.put_file(src)
        # Second put of identical content: the file is already in place (no recopy).
        store.put_file(src)
        assert store.stats()["blobs"] == 1

        other = tmp_path / "other.bin"
        other.write_bytes(b"will fail mid-write")

        def broken_fsync(fd: int) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(os, "fsync", broken_fsync)
        with pytest.raises(OSError, match="disk full"):
            store.put_file(other, source_id="fail-id")
        monkeypatch.undo()
        # The failed copy left no temp file and no index row.
        temps = [q for q in store.root.rglob("*.tmp*")]
        assert temps == []
        assert store.lookup_source("fail-id") is None
        assert store.stats()["blobs"] == 1


def test_copy_to_detects_shrunk_blob(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "shrink.bin"
    src.write_bytes(b"full size payload")
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src)
        store.blob_path(sha).write_bytes(b"tiny")  # simulate on-disk corruption
        with pytest.raises(GofileError, match="shrank"):
            store.copy_to(sha, tmp_path / "out.bin")
        assert not (tmp_path / "out.bin").exists()


def test_copy_to_cleans_temp_when_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "wfail.bin"
    src.write_bytes(b"payload for write failure")
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src)

        def broken_fsync(fd: int) -> None:
            raise OSError("io error")

        monkeypatch.setattr(os, "fsync", broken_fsync)
        with pytest.raises(OSError, match="io error"):
            store.copy_to(sha, tmp_path / "dest.bin")
        monkeypatch.undo()
        assert list(tmp_path.glob("dest.bin.gftcache*")) == []


def test_has_blob_is_false_when_stat_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "stat.bin"
    src.write_bytes(b"stat me")
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src)

        def broken_stat(self: Path, *args: object, **kwargs: object) -> object:
            raise OSError("stale handle")

        monkeypatch.setattr(Path, "is_file", lambda self: True)
        monkeypatch.setattr(Path, "stat", broken_stat)
        assert store.has_blob(sha) is False


def test_purge_tolerates_missing_blob_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "gone.bin"
    src.write_bytes(b"file will vanish")
    with _store(tmp_path, monkeypatch) as store:
        sha = store.put_file(src)
        store.blob_path(sha).unlink()
        report = store.purge()
        assert report["removed"] == 1
        assert store.stats()["blobs"] == 0


def test_eviction_continues_past_missing_and_busy_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _store(tmp_path, monkeypatch) as store:
        a = tmp_path / "a.bin"
        a.write_bytes(b"A" * 60)
        b = tmp_path / "b.bin"
        b.write_bytes(b"B" * 60)
        sha_a = store.put_file(a, source_id="a-id")
        sha_b = store.put_file(b, source_id="b-id")
        # Shrink the quota and sabotage both candidates: A's file is already gone,
        # B's unlink reports a transient error. Eviction must skip both and finish.
        store.max_bytes = 10
        store.blob_path(sha_a).unlink()
        real_unlink = os.unlink

        def flaky_unlink(path: object, **kwargs: object) -> None:
            if str(path).endswith(sha_b):
                raise OSError("busy")
            return real_unlink(path, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(os, "unlink", flaky_unlink)
        c = tmp_path / "c.bin"
        c.write_bytes(b"C" * 60)
        sha_c = store.put_file(c, source_id="c-id")
        monkeypatch.undo()
        # A dropped out of the index when its file vanished; B stayed (busy); C landed.
        assert store.lookup_source("a-id") is None
        assert store.lookup_source("b-id") == sha_b
        assert store.has_blob(sha_c)


def test_single_protected_blob_eviction_pass_ends_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _store(tmp_path, monkeypatch, max_bytes=10) as store:
        only = tmp_path / "only.bin"
        only.write_bytes(b"only blob over quota")
        sha = store.put_file(only)  # newest is protected: eviction skips it and finishes
        assert store.has_blob(sha)
        assert store.stats()["blobs"] == 1


def test_index_schema_failure_closes_the_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))

    class BrokenConn:
        def __init__(self) -> None:
            self.closed = False

        def execute(self, *args: object, **kwargs: object) -> object:
            raise sqlite3.OperationalError("disk I/O error")

        def close(self) -> None:
            self.closed = True

    opened = BrokenConn()
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: opened)
    with pytest.raises(GofileError, match="index"):
        BlobStore()
    assert opened.closed is True
