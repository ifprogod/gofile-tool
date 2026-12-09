"""Pack direct unpack failure modes: missing parts, manifest tampering, and parity loss."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack
from tests.support.pack_manifest import (
    drop_remote,
    pack_part_urls,
    read_manifest,
    upload_pack,
    write_manifest,
)
from tests.support.repo_client import DirectUnpackClient, FakeResp


def test_pack_direct_unpack_part_failure_modes(tmp_path: Path) -> None:
    # 1) HTTP 500 on a part with no parity -> a transport error, never "corrupt pack".
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="f1.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    with pytest.raises(GofileError) as exc1:
        pack.pack_download(client, code, tmp_path / "p1", direct_unpack=True)
    assert exc1.value.code == "NETWORK_ERROR" and "HTTP 500" in str(exc1.value)

    # 1b) HTTP 429 keeps its own code.
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="f1b.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 429
    with pytest.raises(GofileError) as exc1b:
        pack.pack_download(client, code, tmp_path / "p1b", direct_unpack=True)
    assert exc1b.value.code == "RATE_LIMIT"

    # 1c) A transient store error is replayed within the retry budget and then succeeds.
    client = DirectUnpackClient()
    client.retries = 2
    src1c, code, _m = upload_pack(client, tmp_path, name="f1c.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)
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
    src1d, code, _m = upload_pack(client, tmp_path, name="f1d.bin", parity_shards=1)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)
    client.http_status_override[part_url] = 500
    res1d = pack.pack_download(client, code, tmp_path / "p1d", direct_unpack=True)
    assert res1d["ok"] is True and res1d["recovered_shards"] == 1
    assert res1d["warnings"] and "healed from parity" in res1d["warnings"][0]
    assert (tmp_path / "p1d" / "f1d.bin").read_bytes() == src1d.read_bytes()

    # 1e) HTTP 403/404 are access / not-found errors, never "corrupt pack".
    for denied_status, denied_code in ((403, "ACCESS_DENIED"), (404, "NOT_FOUND")):
        client = DirectUnpackClient()
        _src, denied_id, _m = upload_pack(
            client, tmp_path, name=f"f1e{denied_status}.bin", parity_shards=0
        )
        part_url = next(url for url in pack_part_urls(client, denied_id).values() if "part" in url)
        client.http_status_override[part_url] = denied_status
        with pytest.raises(GofileError) as exc1e:
            pack.pack_download(
                client, denied_id, tmp_path / f"p1e{denied_status}", direct_unpack=True
            )
        assert exc1e.value.code == denied_code and exc1e.value.http_status == denied_status

    # 1f) A deadline during a part fetch keeps its own code when parity cannot cover it.
    client = DirectUnpackClient()
    _src, deadline_id, _m = upload_pack(client, tmp_path, name="f1f.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, deadline_id).values() if "part" in url)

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
    src1g, healed_id, _m = upload_pack(client, tmp_path, name="f1g.bin", parity_shards=1)
    part_url = next(url for url in pack_part_urls(client, healed_id).values() if "part" in url)
    client.http_status_override[part_url] = 403
    res1g = pack.pack_download(client, healed_id, tmp_path / "p1g", direct_unpack=True)
    assert res1g["ok"] is True and res1g["recovered_shards"] == 1
    assert (tmp_path / "p1g" / "f1g.bin").read_bytes() == src1g.read_bytes()

    # 2) Part payload larger than the manifest entry.
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="f2.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"X" * (1024 * 1024 + 64), {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p2", direct_unpack=True)

    # 3) Corrupt part payload (SHA-256 mismatch).  Select the full-size first
    # part explicitly: concurrent uploads may insert later parts in any order.
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="f3.bin", parity_shards=0)
    part_url = next(
        url for name, url in pack_part_urls(client, code).items() if name.endswith(".part.000000")
    )
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"Z" * 4096, {}) if url == part_url else None
    )
    with pytest.raises(GofileError, match="exceed parity"):
        pack.pack_download(client, code, tmp_path / "p3", direct_unpack=True)

    # 4) Transport failure (requests.RequestException).
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="f4.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)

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
    _src, code, _m = upload_pack(client, tmp_path, name="f5.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code).values() if "part" in url)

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
    src6, code6, _m6 = upload_pack(client, tmp_path, name="f6.bin", parity_shards=0)
    part_url = next(url for url in pack_part_urls(client, code6).values() if "part" in url)
    body = client.http_blobs[part_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == part_url else None
    )
    res6 = pack.pack_download(client, code6, tmp_path / "p6", direct_unpack=True)
    assert res6["ok"] is True
    assert (tmp_path / "p6" / "f6.bin").read_bytes() == src6.read_bytes()


def test_pack_direct_unpack_manifest_tampering(tmp_path: Path) -> None:
    # 1) Reassembled SHA-256 mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = upload_pack(client, tmp_path, name="t1.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc["sha256"] = "0" * 64
    write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="failed SHA-256 verification"):
        pack.pack_download(client, code, tmp_path / "t1", direct_unpack=True)

    # 2) Merkle root mismatch.
    client = DirectUnpackClient()
    _src, code, manifest_url = upload_pack(client, tmp_path, name="t2.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc["merkle_sha256"] = "1" * 64
    write_manifest(client, manifest_url, doc)
    with pytest.raises(GofileError, match="Merkle root mismatch"):
        pack.pack_download(client, code, tmp_path / "t2", direct_unpack=True)

    # 3) Manifest without a Merkle root still verifies.
    client = DirectUnpackClient()
    src3, code3, manifest_url = upload_pack(client, tmp_path, name="t3.bin", parity_shards=0)
    doc = read_manifest(client, manifest_url)
    doc.pop("merkle_sha256", None)
    write_manifest(client, manifest_url, doc)
    res3 = pack.pack_download(client, code3, tmp_path / "t3", direct_unpack=True)
    assert res3["ok"] is True
    assert (tmp_path / "t3" / "t3.bin").read_bytes() == src3.read_bytes()

    # 4) Parity block that no longer matches the healed shard.
    client = DirectUnpackClient()
    _src, code, manifest_url = upload_pack(client, tmp_path, name="t4.bin", parity_shards=2)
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
    write_manifest(client, manifest_url, doc)
    drop_remote(client, code, ".part.000000")
    with pytest.raises(GofileError, match="healed shard failed SHA-256"):
        pack.pack_download(client, code, tmp_path / "t4", workers=2, direct_unpack=True)


def test_pack_direct_unpack_parity_failures(tmp_path: Path) -> None:
    # 1) Parity block that cannot be fetched: the second parity block still heals the data.
    client = DirectUnpackClient()
    src1, code, _m = upload_pack(client, tmp_path, name="q1.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_status_override[parity_url] = 500
    drop_remote(client, code, ".part.000000")
    res1 = pack.pack_download(client, code, tmp_path / "q1", workers=2, direct_unpack=True)
    assert res1["recovered_shards"] == 1
    assert (tmp_path / "q1" / "q1.bin").read_bytes() == src1.read_bytes()

    # 2) Parity block whose payload no longer matches the manifest digest.
    client = DirectUnpackClient()
    src2, code2, _m2 = upload_pack(client, tmp_path, name="q2.bin", parity_shards=2)
    parity_url = next(
        str(entry["link"])
        for entry in client.folders[code2]["children"].values()
        if ".parity." in str(entry["name"])
    )
    client.http_blobs[parity_url] = b"P" * (1024 * 1024)
    drop_remote(client, code2, ".part.000000")
    res2 = pack.pack_download(
        client2 := client, code2, tmp_path / "q2", workers=2, direct_unpack=True
    )
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "q2" / "q2.bin").read_bytes() == src2.read_bytes()
    assert client2 is client
