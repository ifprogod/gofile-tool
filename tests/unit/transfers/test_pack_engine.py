"""Pack engine: parity shards, upload validation, zero-disk buffer, direct unpack, fallback."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack, signing
from tests.support.pack_manifest import pack_manifest_url, read_manifest
from tests.support.repo_client import DirectUnpackClient, FakeResp, InMemoryGofileRepoClient


def _pack_part_urls(client: Any, code: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in client.folders[code]["children"].values():
        name = str(entry["name"])
        if ".part." in name or ".parity." in name:
            out[name] = str(entry["link"])
    return out


def _upload_pack(
    client: Any,
    tmp_path: Path,
    *,
    name: str = "data.bin",
    size: int = 2 * 1024 * 1024 + 3333,
    parity_shards: int = 2,
    sign_private_key: str | None = None,
    chunk_size: int = 1024 * 1024,
) -> tuple[Path, str, str]:
    src = tmp_path / name
    src.write_bytes(os.urandom(size))
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=chunk_size,
        parity_shards=parity_shards,
        sign_private_key=sign_private_key,
    )
    code = str(up["pack_folder_id"])
    return src, code, pack_manifest_url(client, code)


def _write_manifest(client: Any, url: str, doc: dict[str, Any]) -> None:
    client.http_blobs[url] = json.dumps(doc, indent=2).encode("utf-8")


def _drop_remote(client: Any, code: str, suffix: str) -> str:
    """Remove one remote child whose name ends with `suffix` and return its URL."""
    for key, entry in list(client.folders[code]["children"].items()):
        if str(entry["name"]).endswith(suffix):
            del client.folders[code]["children"][key]
            return str(entry["link"])
    raise AssertionError(f"no remote child ending with {suffix}")


def test_pack_reed_solomon_direct_unpack_signing_and_inspect(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["pack-parent"] = {
        "id": "pack-parent",
        "name": "pack-parent",
        "type": "folder",
        "children": {},
    }
    src_file = tmp_path / "dataset.bin"
    payload = os.urandom(2 * 1024 * 1024 + 3333)
    src_file.write_bytes(payload)
    sign_kp = signing.generate_ed25519_keypair()

    up = pack.pack_upload(
        client,
        src_file,
        folder_id="pack-parent",
        chunk_size=1024 * 1024,
        workers=3,
        parity_shards=2,
        sign_private_key=sign_kp["private_key"],
    )
    assert up["parity_shards"] == 2 and up["signed"] is True and up["merkle_sha256"]
    pack_code = up["pack_folder_id"]

    # Inspect remote manifest + signature without downloading parts
    inspected = pack.pack_inspect(client, pack_code, verify_pubkey=sign_kp["public_key"])
    assert inspected["parity_shards"] == 2 and inspected["signature_verified"] is True

    # Delete ONE data part from remote folder -> direct_unpack heals via Reed-Solomon!
    pchildren = client.folders[pack_code]["children"]
    part0_id = next(k for k, v in pchildren.items() if v["name"].endswith(".part.000000"))
    del pchildren[part0_id]

    out_dir = tmp_path / "unpacked"
    dl = pack.pack_download(
        client,
        pack_code,
        out_dir,
        workers=2,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
    )
    assert dl["ok"] is True and dl["recovered_shards"] == 1
    assert (out_dir / "dataset.bin").read_bytes() == payload


def test_pack_upload_validation_single_pass_and_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "payload.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 5))

    with pytest.raises(GofileError, match="chunk_size"):
        pack.pack_upload(client, src, chunk_size=1024)
    with pytest.raises(GofileError, match="workers"):
        pack.pack_upload(client, src, workers=0)
    with pytest.raises(GofileError, match="parity_shards"):
        pack.pack_upload(client, src, parity_shards=99)
    with pytest.raises(GofileError, match="regular file"):
        pack.pack_upload(client, tmp_path / "missing.bin")

    # R-09: a parity pack above the data-shard ceiling raises chunk_size instead of failing.
    monkeypatch.setattr(pack.manifest, "MAX_DATA_SHARDS", 1)
    monkeypatch.setattr(pack.send, "MAX_DATA_SHARDS", 1)
    limited = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=1
    )
    assert limited["part_count"] == 1
    assert limited["chunk_size"] == 2 * 1024 * 1024
    assert limited["warnings"] and "at most 1 data shards" in limited["warnings"][0]
    monkeypatch.undo()

    progress: list[tuple[int, int]] = []
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=1024 * 1024,
        single_pass=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert up["pack_version"] == 2
    assert up["sha256"] == up["merkle_sha256"]
    assert progress and progress[-1] == (src.stat().st_size, src.stat().st_size)

    # `folder_id=None` resolves the account root folder instead.
    up2 = pack.pack_upload(client, src, chunk_size=1024 * 1024)
    assert up2["ok"] is True and up2["pack_folder_id"]


def test_pack_zero_disk_buffer_upload_and_shard_striping(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    end = time.monotonic() + 30
    res = pack._upload_raw_buffer(client, b"hello-bytes", "x.bin", "root1", end, direct=True)
    assert res["file_id"] == "up1" and res["sha256"] == hashlib.sha256(b"hello-bytes").hexdigest()

    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.token = ""
    src = tmp_path / "shard.bin"
    src.write_bytes(os.urandom(2 * 1024 * 1024 + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=2, shard_clients=[aux]
    )
    assert up["pack_version"] == 2
    assert aux.token == "tok-fresh"
    code = str(up["pack_folder_id"])
    doc = read_manifest(client, pack_manifest_url(client, code))
    shard_codes = {p.get("shard_code") for p in doc["parts"]}
    assert shard_codes and all(sc for sc in shard_codes)
    assert all(p.get("shard_code") for p in doc.get("parity", []))

    # Inspect resolves the shard folder and reports the shard part as present.
    insp = pack.pack_inspect(client, code)
    assert insp["missing_parts"] == []
    shard_code = next(sc for sc in shard_codes if sc)
    for key, entry in list(client.folders[shard_code]["children"].items()):
        if ".part." in str(entry["name"]):
            del client.folders[shard_code]["children"][key]
            break
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1
    assert insp2["healable"] is True

    # The zero-temp-disk unpack resolves shard parts through their shard folder.
    direct = DirectUnpackClient()
    direct.folders = client.folders
    direct.http_blobs = client.http_blobs
    direct.files_by_id = client.files_by_id
    restored = pack.pack_download(direct, code, tmp_path / "shard_out", direct_unpack=True)
    assert restored["ok"] is True
    assert (tmp_path / "shard_out" / "shard.bin").read_bytes() == src.read_bytes()


def test_pack_shard_target_falls_back_to_folder_id(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.info_code = ""
    src = tmp_path / "shard2.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 3))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, shard_clients=[aux]
    )
    code = str(up["pack_folder_id"])
    doc = read_manifest(client, pack_manifest_url(client, code))
    shard_codes = [p.get("shard_code") for p in doc["parts"] if p.get("shard_code")]
    assert shard_codes and all(sc in client.folders for sc in shard_codes)


def test_pack_inspect_error_branches(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_inspect(client, "empty")

    client.token = ""
    src, code, manifest_url = _upload_pack(client, tmp_path, parity_shards=0)
    assert client.token == "tok-fresh"

    client.http_status_override[manifest_url] = 500
    with pytest.raises(GofileError, match="Remote fetch failed"):
        pack.pack_inspect(client, code)
    del client.http_status_override[manifest_url]

    # An empty chunk in the manifest stream is skipped.
    body = client.http_blobs[manifest_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == manifest_url else None
    )
    assert pack.pack_inspect(client, code)["ok"] is True
    client.get_hook = None

    # A remote entry without a usable name is ignored while indexing the pack.
    class OddWalkClient(InMemoryGofileRepoClient):
        def walk(
            self, code: str, *, password: str | None = None, **kw: Any
        ) -> list[dict[str, Any]]:
            items = list(super().walk(code, password=password, **kw))
            items.append({"name": None, "link": "https://store1.gofile.io/download/x/y"})
            return items

    odd = OddWalkClient()
    odd.folders = client.folders
    odd.http_blobs = client.http_blobs
    odd.files_by_id = client.files_by_id
    assert pack.pack_inspect(odd, code)["ok"] is True

    client.token = ""
    assert pack.pack_inspect(client, code)["ok"] is True
    assert client.token == "tok-fresh"

    insp = pack.pack_inspect(client, code)
    assert insp["signature_verified"] is False
    assert insp["pack_version"] == 1 and insp["healable"] is True

    _drop_remote(client, code, ".part.000000")
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1


def test_pack_direct_unpack_guard_clauses(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_download(client, "empty", tmp_path / "o1", direct_unpack=True)

    src, code, _manifest_url = _upload_pack(client, tmp_path, parity_shards=0)
    out = tmp_path / "guard"
    out.mkdir()
    (out / "data.bin").write_bytes(b"occupied")
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)

    client.token = ""
    ok = pack.pack_download(client, code, tmp_path / "guard2", direct_unpack=True)
    assert ok["ok"] is True and client.token == "tok-fresh"


def test_pack_direct_unpack_heals_with_parity_and_progress(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src, code, manifest_url = _upload_pack(client, tmp_path, parity_shards=2)
    parts = _pack_part_urls(client, code)
    data_url = next(url for name, url in parts.items() if ".part.000000" in name)
    parity_url = next(url for name, url in parts.items() if ".parity." in name)

    # A missing data shard is healed through the Reed-Solomon parity block.
    _drop_remote(client, code, ".part.000000")
    out = tmp_path / "healed"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        workers=2,
        direct_unpack=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["recovered_shards"] == 1 and res["zero_temp_disk"] is True
    assert (out / "data.bin").read_bytes() == src.read_bytes()
    assert progress

    # A missing parity block is tolerated while another parity block still heals the data.
    client2 = DirectUnpackClient()
    src2, code2, _m2 = _upload_pack(client2, tmp_path, name="h2.bin", parity_shards=2)
    _drop_remote(client2, code2, ".part.000000")
    _drop_remote(client2, code2, ".parity.000001")
    res2 = pack.pack_download(client2, code2, tmp_path / "healed2", workers=2, direct_unpack=True)
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "healed2" / "h2.bin").read_bytes() == src2.read_bytes()
    assert data_url and parity_url


def test_pack_direct_unpack_part_failure_modes(tmp_path: Path) -> None:
    # 1) HTTP 500 on a part with no parity -> a transport error, never "corrupt pack".
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f1.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    with pytest.raises(GofileError) as exc1:
        pack.pack_download(client, code, tmp_path / "p1", direct_unpack=True)
    assert exc1.value.code == "NETWORK_ERROR" and "HTTP 500" in str(exc1.value)

    # 1b) HTTP 429 keeps its own code.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f1b.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 429
    with pytest.raises(GofileError) as exc1b:
        pack.pack_download(client, code, tmp_path / "p1b", direct_unpack=True)
    assert exc1b.value.code == "RATE_LIMIT"

    # 1c) A transient store error is replayed within the retry budget and then succeeds.
    client = DirectUnpackClient()
    client.retries = 2
    src1c, code, _m = _upload_pack(client, tmp_path, name="f1c.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    body = client.http_blobs[part_url]
    calls = {"n": 0}

    def _flaky(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url != part_url:
            return None
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(503, b"", {"Retry-After": "0"})
        return FakeResp(200, body, {})

    client.get_hook = _flaky
    res1c = pack.pack_download(client, code, tmp_path / "p1c", direct_unpack=True)
    assert res1c["ok"] is True and calls["n"] == 2
    assert (tmp_path / "p1c" / "f1c.bin").read_bytes() == src1c.read_bytes()

    # 1d) With parity, a part the store never serves is healed and reported as a warning.
    client = DirectUnpackClient()
    src1d, code, _m = _upload_pack(client, tmp_path, name="f1d.bin", parity_shards=1)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    res1d = pack.pack_download(client, code, tmp_path / "p1d", direct_unpack=True)
    assert res1d["ok"] is True and res1d["recovered_shards"] == 1
    assert res1d["warnings"] and "healed from parity" in res1d["warnings"][0]
    assert (tmp_path / "p1d" / "f1d.bin").read_bytes() == src1d.read_bytes()

    # 1e) HTTP 403/404 are access / not-found errors, never "corrupt pack".
    for denied_status, denied_code in ((403, "ACCESS_DENIED"), (404, "NOT_FOUND")):
        client = DirectUnpackClient()
        _src, denied_id, _m = _upload_pack(
            client, tmp_path, name=f"f1e{denied_status}.bin", parity_shards=0
        )
        part_url = next(url for url in _pack_part_urls(client, denied_id).values() if "part" in url)
        client.http_status_override[part_url] = denied_status
        with pytest.raises(GofileError) as exc1e:
            pack.pack_download(
                client, denied_id, tmp_path / f"p1e{denied_status}", direct_unpack=True
            )
        assert exc1e.value.code == denied_code and exc1e.value.http_status == denied_status

    # 1f) A deadline during a part fetch keeps its own code when parity cannot cover it.
    client = DirectUnpackClient()
    _src, deadline_id, _m = _upload_pack(client, tmp_path, name="f1f.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, deadline_id).values() if "part" in url)

    def _deadline(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise GofileError("DEADLINE", "deadline exceeded")
        return None

    client.get_hook = _deadline
    with pytest.raises(GofileError) as exc1f:
        pack.pack_download(client, deadline_id, tmp_path / "p1f", direct_unpack=True)
    assert exc1f.value.code == "DEADLINE"

    # 1g) With parity, a denied part is healed and reported as a warning.
    client = DirectUnpackClient()
    src1g, healed_id, _m = _upload_pack(client, tmp_path, name="f1g.bin", parity_shards=1)
    part_url = next(url for url in _pack_part_urls(client, healed_id).values() if "part" in url)
    client.http_status_override[part_url] = 403
    res1g = pack.pack_download(client, healed_id, tmp_path / "p1g", direct_unpack=True)
    assert res1g["ok"] is True and res1g["recovered_shards"] == 1
    assert (tmp_path / "p1g" / "f1g.bin").read_bytes() == src1g.read_bytes()

    # 2) Part payload larger than the manifest entry.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f2.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"X" * (1024 * 1024 + 64), {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p2", direct_unpack=True)

    # 3) Corrupt part payload (SHA-256 mismatch).  Select the full-size first
    # part explicitly: concurrent uploads may insert later parts in any order.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f3.bin", parity_shards=0)
    part_url = next(
        url for name, url in _pack_part_urls(client, code).items() if name.endswith(".part.000000")
    )
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"Z" * 4096, {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p3", direct_unpack=True)

    # 4) Transport failure (requests.RequestException).
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f4.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)

    def _raise_request(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise requests.RequestException("boom")
        return None

    client.get_hook = _raise_request
    with pytest.raises(GofileError) as exc4:
        pack.pack_download(client, code, tmp_path / "p4", direct_unpack=True)
    assert exc4.value.code == "NETWORK_ERROR"

    # 5) Unexpected exception -> fatal worker error, partial file removed.
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="f5.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code).values() if "part" in url)

    def _raise_fatal(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == part_url:
            raise RuntimeError("fatal")
        return None

    client.get_hook = _raise_fatal
    out5 = tmp_path / "p5"
    with pytest.raises(RuntimeError):
        pack.pack_download(client, code, out5, direct_unpack=True)
    assert not (out5 / "data.bin").exists()

    # 6) An empty chunk in the stream is skipped.
    client = DirectUnpackClient()
    src6, code6, _m6 = _upload_pack(client, tmp_path, name="f6.bin", parity_shards=0)
    part_url = next(url for url in _pack_part_urls(client, code6).values() if "part" in url)
    body = client.http_blobs[part_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == part_url else None
    )
    res6 = pack.pack_download(client, code6, tmp_path / "p6", direct_unpack=True)
    assert res6["ok"] is True
    assert (tmp_path / "p6" / "f6.bin").read_bytes() == src6.read_bytes()


def test_pack_direct_unpack_worker_early_exit(tmp_path: Path) -> None:
    """A fatal worker error stops the remaining parts of the same pack."""
    client = DirectUnpackClient()
    _src, code, _m = _upload_pack(client, tmp_path, name="w.bin", parity_shards=0)
    urls = _pack_part_urls(client, code)
    first_url = next(url for name, url in urls.items() if ".part.000000" in name)

    def _raise_fatal(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == first_url:
            raise RuntimeError("fatal-first")
        return None

    client.get_hook = _raise_fatal
    with pytest.raises(RuntimeError):
        pack.pack_download(client, code, tmp_path / "wout", workers=1, direct_unpack=True)


def test_pack_direct_unpack_manifest_tampering(tmp_path: Path) -> None:
    # 1) Reassembled SHA-256 mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t1.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc["sha256"] = "0" * 64
    _write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="failed SHA-256 verification"):
        pack.pack_download(client, code, tmp_path / "t1", direct_unpack=True)

    # 2) Merkle root mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t2.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc["merkle_sha256"] = "1" * 64
    _write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="Merkle root mismatch"):
        pack.pack_download(client, code, tmp_path / "t2", direct_unpack=True)

    # 3) Manifest without a Merkle root still verifies.
    client = DirectUnpackClient()
    src3, code3, manifest_url = _upload_pack(client, tmp_path, name="t3.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc.pop("merkle_sha256", None)
    _write_manifest(client, manifest_url, doc)
    res3 = pack.pack_download(client, code3, tmp_path / "t3", direct_unpack=True)
    assert res3["ok"] is True
    assert (tmp_path / "t3" / "t3.bin").read_bytes() == src3.read_bytes()

    # 4) Parity block that no longer matches the healed shard.
    client = DirectUnpackClient()
    _src, code, manifest_url = _upload_pack(client, tmp_path, name="t4.bin", parity_shards=2)
    doc = read_manifest(client, manifest_url)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code]["children"].values()
        if ".parity." in str(entry["name"])
    )
    forged = b"F" * (1024 * 1024)
    client.http_blobs[parity_url] = forged
    for entry in doc["parity"]:
        if str(entry["name"]) in parity_url:
            entry["sha256"] = hashlib.sha256(forged).hexdigest()
    _write_manifest(client, manifest_url, doc)
    _drop_remote(client, code, ".part.000000")
    with pytest.raises(GofileError, match="healed shard failed SHA-256"):
        pack.pack_download(client, code, tmp_path / "t4", workers=2, direct_unpack=True)


def test_pack_direct_unpack_parity_failures(tmp_path: Path) -> None:
    # 1) Parity block that cannot be fetched: the second parity block still heals the data.
    client = DirectUnpackClient()
    src1, code, _m = _upload_pack(client, tmp_path, name="q1.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_status_override[parity_url] = 500
    _drop_remote(client, code, ".part.000000")
    res1 = pack.pack_download(client, code, tmp_path / "q1", workers=2, direct_unpack=True)
    assert res1["recovered_shards"] == 1
    assert (tmp_path / "q1" / "q1.bin").read_bytes() == src1.read_bytes()

    # 2) Parity block whose payload no longer matches the manifest digest.
    client = DirectUnpackClient()
    src2, code2, _m2 = _upload_pack(client, tmp_path, name="q2.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code2]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_blobs[parity_url] = b"P" * (1024 * 1024)
    _drop_remote(client, code2, ".part.000000")
    res2 = pack.pack_download(
        client2 := client, code2, tmp_path / "q2", workers=2, direct_unpack=True
    )
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "q2" / "q2.bin").read_bytes() == src2.read_bytes()
    assert client2 is client


def test_pack_fallback_download_path(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    sign_kp = signing.generate_ed25519_keypair()
    src, code, _m = _upload_pack(
        client, tmp_path, name="fb.bin", parity_shards=0, sign_private_key=sign_kp["private_key"]
    )
    out = tmp_path / "fb"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["ok"] is True and res["zero_temp_disk"] is False
    assert (out / "fb.bin").read_bytes() == src.read_bytes()
    assert progress
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)
