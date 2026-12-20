"""`download --use-cache`: repeat downloads materialize from the local blob store."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.repo_client import DirectUnpackClient


@pytest.fixture()
def cache_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("GFT_CACHE_MAX_BYTES", raising=False)
    return tmp_path


def test_verified_download_fills_cache_and_hit_skips_network(
    cache_env: Path,
) -> None:
    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "src.bin"
    payload.write_bytes(b"cache-me" * 400)
    client.upload(payload, folder_id="root1")

    out1 = cache_env / "dl1"
    first = client.download("root1", out1, use_cache=True)
    assert first and first[0]["ok"] is True and "cached" not in first[0]
    assert (out1 / "src.bin").read_bytes() == payload.read_bytes()

    # A second run with the cache must not touch the transfer path at all.
    calls = {"n": 0}

    def _forbid(url: str, headers: dict, kw: dict) -> object:
        calls["n"] += 1
        raise AssertionError(f"unexpected network GET on cache hit: {url}")

    client.get_hook = _forbid
    out2 = cache_env / "dl2"
    second = client.download("root1", out2, use_cache=True)
    client.get_hook = None
    assert second and second[0]["ok"] is True
    assert second[0]["cached"] is True
    assert calls["n"] == 0
    assert (out2 / "src.bin").read_bytes() == payload.read_bytes()


def test_unverified_download_does_not_fill(cache_env: Path) -> None:
    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "raw.bin"
    payload.write_bytes(b"unverified payload")
    client.upload(payload, folder_id="root1")

    out = cache_env / "dl"
    res = client.download("root1", out, verify=False, use_cache=True)
    assert res and res[0]["ok"] is True

    from gofile_tool.cache import BlobStore

    with BlobStore() as store:
        assert store.stats()["blobs"] == 0


def test_existing_destination_falls_back_to_normal_path(cache_env: Path) -> None:
    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "clash.bin"
    payload.write_bytes(b"original content")
    client.upload(payload, folder_id="root1")

    out = cache_env / "dl"
    client.download("root1", out, use_cache=True)

    # Same destination exists with different bytes: the network path must decide.
    (out / "clash.bin").write_bytes(b"different bytes!")
    client.get_hook = None
    clash = client.download("root1", out, use_cache=True)
    assert clash and clash[0]["ok"] is False
    assert clash[0]["error"]["code"] == "COLLISION"


def test_cache_hit_skips_unidentified_source_and_unreadable_blob(
    cache_env: Path,
) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    # No usable source id: the network path must run. Close each SQLite store.
    with BlobStore() as store:
        assert _cache_hit(store, {"name": "x.bin"}, cache_env) is None
        assert _cache_hit(store, {"id": None, "name": "x.bin"}, cache_env) is None

    # A blob whose file cannot be opened falls back instead of failing the download.
    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "locked.bin"
    payload.write_bytes(b"locked payload bytes")
    client.upload(payload, folder_id="root1")
    out = cache_env / "dl_locked"
    client.download("root1", out, use_cache=True)

    with BlobStore() as store:
        file_id = next(
            entry["id"]
            for entry in client.folders["root1"]["children"].values()
            if entry.get("type") == "file"
        )
        sha = store.lookup_source(file_id)
        assert sha
        blob = store.blob_path(sha)
        mode = blob.stat().st_mode
        blob.chmod(0o000)
        try:
            fallback = _cache_hit(
                store,
                {"id": file_id, "name": "locked.bin", "size": payload.stat().st_size},
                cache_env / "dl_locked2",
            )
            assert fallback is None
        finally:
            blob.chmod(mode)


def test_fill_warns_instead_of_failing(cache_env: Path) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_fill

    store = BlobStore()
    # A result without a path is ignored quietly.
    _cache_fill(store, {"id": "s"}, {"ok": True})

    # A store failure appends a warning instead of raising.
    def broken_put(path: object, source_id: object = None) -> str:
        raise OSError("quota unreachable")

    store.put_file = broken_put  # type: ignore[method-assign]
    result: dict = {"ok": True, "path": str(cache_env / "missing.bin")}
    _cache_fill(store, {"id": "s"}, result)
    assert result["warnings"] and "Blob cache fill failed" in result["warnings"][0]
    store.close()


def test_cache_hit_rejects_denied_and_frozen_records(cache_env: Path) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "access.bin"
    payload.write_bytes(b"access check payload")
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_acc", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    with BlobStore() as store:
        base = {"id": file_id, "name": "access.bin", "size": payload.stat().st_size}
        assert _cache_hit(store, dict(base, canAccess=False), cache_env / "d1") is None
        assert _cache_hit(store, dict(base, isFrozen=True), cache_env / "d2") is None
        # A record that passes the checks still hits.
        hit = _cache_hit(store, dict(base, canAccess=True), cache_env / "d3")
        assert hit is not None and hit["cached"] is True


def test_cache_hit_detects_corrupted_blob_bytes(cache_env: Path) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "corrupt.bin"
    payload.write_bytes(b"A" * 5000)
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_cor", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    with BlobStore() as store:
        sha = store.lookup_source(file_id)
        assert sha
        blob = store.blob_path(sha)
        raw = bytearray(blob.read_bytes())
        raw[10] ^= 0xFF  # same size, different bytes
        blob.write_bytes(bytes(raw))
        hit = _cache_hit(
            store,
            {"id": file_id, "name": "corrupt.bin", "size": payload.stat().st_size},
            cache_env / "dl_cor2",
        )
        assert hit is None  # network path decides; bad bytes are never published


def test_cache_hit_honors_cancel_and_deadline(cache_env: Path) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "slow.bin"
    payload.write_bytes(b"s" * 4000)
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_slow", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )

    class _CancelledClient:
        deadline = 60.0

        def remaining(self, end: float) -> float:
            raise GofileError("CANCELLED", "Transfer cancelled")

    class _ExpiredClient:
        deadline = -1.0

        def remaining(self, end: float) -> float:
            raise GofileError("DEADLINE", "Operation deadline exceeded", retryable=True)

    with BlobStore() as store:
        record = {"id": file_id, "name": "slow.bin", "size": payload.stat().st_size}
        with pytest.raises(GofileError) as cancelled:
            _cache_hit(store, record, cache_env / "dl_c1", client=_CancelledClient())
        assert cancelled.value.code == "CANCELLED"
        with pytest.raises(GofileError) as expired:
            _cache_hit(store, record, cache_env / "dl_c2", client=_ExpiredClient())
        assert expired.value.code == "DEADLINE"


def test_cache_hit_refreshes_lru_access(cache_env: Path) -> None:
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "lru.bin"
    payload.write_bytes(b"lru payload bytes")
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_lru", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    with BlobStore() as store:
        sha = store.lookup_source(file_id)
        assert sha
        with store._lock:
            store._conn.execute("UPDATE blobs SET last_access = 1 WHERE sha256 = ?", (sha,))
            store._conn.commit()
        hit = _cache_hit(
            store,
            {"id": file_id, "name": "lru.bin", "size": payload.stat().st_size},
            cache_env / "dl_lru2",
        )
        assert hit is not None
        with store._lock:
            row = store._conn.execute(
                "SELECT last_access FROM blobs WHERE sha256 = ?", (sha,)
            ).fetchone()
        assert row is not None and int(row[0]) > 1


def test_cache_hit_falls_back_when_destination_is_unsafe(cache_env: Path) -> None:
    """A GofileError inside the hit (e.g. UNSAFE_PATH) degrades to the network path."""
    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "unsafe.bin"
    payload.write_bytes(b"unsafe destination bytes")
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_uns", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    with BlobStore() as store:
        hit = _cache_hit(
            store,
            {"id": file_id, "name": "unsafe.bin", "size": 1, "_parts": "not-a-list"},
            cache_env / "dl_uns2",
        )
        assert hit is None


def test_cache_hit_enforces_the_callers_absolute_deadline(cache_env: Path) -> None:
    """`end` (the run's absolute deadline) must gate the copy, not a fresh budget."""
    from gofile_tool.cache import BlobStore
    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "deadline.bin"
    payload.write_bytes(b"d" * 4000)
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_deadline", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    seen: list[float] = []

    class _SpyClient:
        deadline = 9999.0  # a fresh budget must never win over `end`

        def remaining(self, end: float) -> float:
            seen.append(end)
            raise GofileError("CANCELLED", "Transfer cancelled")

    record = {"id": file_id, "name": "deadline.bin", "size": payload.stat().st_size}
    with BlobStore() as store:
        with pytest.raises(GofileError) as cancelled:
            _cache_hit(store, record, cache_env / "dl_dead_c", client=_SpyClient(), end=123.5)
        assert cancelled.value.code == "CANCELLED"
    assert seen and seen[0] == 123.5


def test_cache_hit_touch_failure_does_not_fail_the_hit(
    cache_env: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A locked/full state dir must not fail an already published cache hit."""
    import logging

    from gofile_tool.cache import BlobStore
    from gofile_tool.transfers.download import _cache_hit

    client = DirectUnpackClient()
    client.retries = 0
    payload = cache_env / "touch.bin"
    payload.write_bytes(b"t" * 64)
    client.upload(payload, folder_id="root1")
    client.download("root1", cache_env / "dl_touch", use_cache=True)

    file_id = next(
        entry["id"]
        for entry in client.folders["root1"]["children"].values()
        if entry.get("type") == "file"
    )
    record = {"id": file_id, "name": "touch.bin", "size": payload.stat().st_size}
    import sqlite3

    with BlobStore() as store:

        def _boom(_sha: str) -> None:
            raise OSError("state directory full")

        store.touch = _boom  # type: ignore[method-assign]
        with caplog.at_level(logging.WARNING, logger="gofile_tool.transfers.download"):
            hit = _cache_hit(store, record, cache_env / "dl_touch2")
    assert hit is not None and hit["ok"] is True and hit["cached"] is True
    assert "blob cache touch failed" in caplog.text

    # A locked SQLite index raises sqlite3.Error, not OSError: same swallow.
    with BlobStore() as store:

        def _db_boom(_sha: str) -> None:
            raise sqlite3.OperationalError("database is locked")

        store.touch = _db_boom  # type: ignore[method-assign]
        with caplog.at_level(logging.WARNING, logger="gofile_tool.transfers.download"):
            hit = _cache_hit(store, record, cache_env / "dl_touch3")
    assert hit is not None and hit["ok"] is True and hit["cached"] is True
