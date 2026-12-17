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

    # No usable source id: the network path must run.
    assert _cache_hit(BlobStore(), {"name": "x.bin"}, cache_env) is None
    assert _cache_hit(BlobStore(), {"id": None, "name": "x.bin"}, cache_env) is None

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
