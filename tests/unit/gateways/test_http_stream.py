"""HTTP gateway: remote slices, virtual files, catalog, listing, ranges, auth, upstream failures."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.gateways import http_stream, range_util
from tests.support.gateway import FakeResp, GatewayClient, http_request, raiser


def test_fetch_remote_slice_variants(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "blob.bin"
    payload = b"0123456789" * 30
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    url = next(iter(client.http_blobs))

    assert range_util.fetch_remote_slice(client, url, 0, 0) == b""
    assert range_util.fetch_remote_slice(client, url, 0, 10) == payload[:10]

    # A server that ignores the Range header returns the whole body.
    client.get_hook = lambda u, h, kw: FakeResp(200, payload, {}) if u == url else None
    assert range_util.fetch_remote_slice(client, url, 15, 20) == payload[15:35]
    client.get_hook = None

    # A server error surfaces as a network error (or rate limit for 429).
    client.get_hook = lambda u, h, kw: FakeResp(500, b"", {}) if u == url else None
    with pytest.raises(GofileError, match="Remote slice failed with HTTP 500") as err500:
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert err500.value.code == "NETWORK_ERROR"
    client.get_hook = lambda u, h, kw: FakeResp(429, b"", {}) if u == url else None
    with pytest.raises(GofileError) as err429:
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert err429.value.code == "RATE_LIMIT"
    # A refused slice is an access error, matching the main download path.
    client.get_hook = lambda u, h, kw: FakeResp(403, b"", {}) if u == url else None
    with pytest.raises(GofileError) as err403:
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert err403.value.code == "ACCESS_DENIED" and err403.value.retryable is False
    client.get_hook = lambda u, h, kw: FakeResp(404, b"", {}) if u == url else None
    with pytest.raises(GofileError) as err404:
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert err404.value.code == "NOT_FOUND" and err404.value.retryable is False
    client.get_hook = None

    # Transient store errors are replayed within the retry budget.
    client.retries = 2
    paused: list[tuple[int, str | None]] = []
    client.pause = lambda attempt, end, retry_after=None: paused.append((attempt, retry_after))
    calls = {"n": 0}

    def flaky(u: str, h: dict[str, str], kw: dict[str, Any]) -> Any:
        if u != url:
            return None
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(503, b"", {"Retry-After": "3"})
        return FakeResp(206, payload[4:8], {})

    client.get_hook = flaky
    assert range_util.fetch_remote_slice(client, url, 4, 4) == payload[4:8]
    assert calls["n"] == 2 and paused == [(0, "3")]

    # A connection-level failure is converted and retried, then reported as NETWORK_ERROR.
    def broken(u: str, h: dict[str, str], kw: dict[str, Any]) -> Any:
        raise requests.ConnectionError("reset")

    client.get_hook = broken
    with pytest.raises(GofileError) as err_conn:
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert err_conn.value.code == "NETWORK_ERROR" and len(paused) == 3

    # Deadlines and cancellation are never replayed.
    def deadline(u: str, h: dict[str, str], kw: dict[str, Any]) -> Any:
        raise GofileError("DEADLINE", "Operation deadline exceeded", retryable=True)

    client.get_hook = deadline
    with pytest.raises(GofileError, match="deadline"):
        range_util.fetch_remote_slice(client, url, 0, 4)
    assert len(paused) == 3

    # Without a pause hook the first transient failure is final.
    del client.pause
    client.get_hook = lambda u, h, kw: FakeResp(500, b"", {}) if u == url else None
    with pytest.raises(GofileError, match="Remote slice failed with HTTP 500"):
        range_util.fetch_remote_slice(client, url, 0, 4)
    client.get_hook = None


def test_remote_virtual_file_modes(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "raw.bin"
    payload = b"abcdefghij"
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    url = next(iter(client.http_blobs))

    raw = range_util.RemoteVirtualFile(client, name="raw.bin", size=10, mode="raw", link=url)
    assert raw.read_range(0, 4) == payload[:4]
    assert raw.read_range(-1, 4) == b""
    assert raw.read_range(0, 0) == b""
    assert raw.read_range(20, 4) == b""
    assert raw.read_range(8, 10) == payload[8:]

    # Pack mode stitches intersecting shards.
    shard_a = tmp_path / "shard0"
    shard_a.write_bytes(b"01234")
    shard_b = tmp_path / "shard1"
    shard_b.write_bytes(b"56789")
    client.upload(shard_a, folder_id="root1")
    client.upload(shard_b, folder_id="root1")
    url_a, url_b = list(client.http_blobs)[1], list(client.http_blobs)[2]
    pack_vf = range_util.RemoteVirtualFile(
        client,
        name="p.bin",
        size=10,
        mode="pack",
        pack_parts=[
            {"name": "p.part.0", "offset": 0, "size": 5, "link": url_a},
            {"name": "p.part.1", "offset": 5, "size": 5, "link": url_b},
        ],
    )
    assert pack_vf.read_range(3, 6) == b"345678"
    assert pack_vf.read_range(0, 20) == b"0123456789"

    # Encrypted mode delegates to `decrypt_range` with the supplied key material.
    from gofile_tool.transfers.crypto import encrypt_file

    plain = tmp_path / "secret.bin"
    plain.write_bytes(b"encrypted payload!")
    enc = tmp_path / "secret.bin.gftenc"
    encrypt_file(plain, enc, "pw")
    client.upload(enc, folder_id="root1")
    enc_url = list(client.http_blobs)[3]
    enc_vf = range_util.RemoteVirtualFile(
        client,
        name="secret.bin",
        size=len(b"encrypted payload!"),
        mode="encrypted",
        link=enc_url,
        cipher_size=enc.stat().st_size,
        passphrase="pw",
    )
    assert enc_vf.read_range(0, 9) == b"encrypted"


def test_build_virtual_catalog_raw_pack_and_encrypted(tmp_path: Path) -> None:
    client = GatewayClient()
    client.token = None

    plain = tmp_path / "plain.txt"
    plain.write_bytes(b"hello world")
    client.upload(plain, folder_id="root1")

    catalog = range_util.build_virtual_catalog(client, "root1")
    assert client.token == "tok-fresh"
    assert "plain.txt" in catalog
    assert catalog["plain.txt"].mode == "raw"
    assert catalog["plain.txt"].size == 11

    # A `.gftpack` folder is unwrapped into a single virtual file.
    manifest = {
        "pack_version": 2,
        "original_name": "big.bin",
        "total_size": 10,
        "sha256": "0" * 64,
        "merkle_sha256": "0" * 64,
        "chunk_size": 5,
        "part_count": 2,
        "parts": [
            {"index": 0, "name": "big.bin.part.0", "offset": 0, "size": 5, "sha256": "a" * 64},
            {"index": 1, "name": "big.bin.part.1", "offset": 5, "size": 5, "sha256": "b" * 64},
        ],
    }
    pack_client = GatewayClient()
    pack_client.folders["packdir"] = {
        "id": "packdir",
        "name": "packdir",
        "type": "folder",
        "children": {},
    }
    msrc = tmp_path / "big.bin.gftpack.json"
    msrc.write_bytes(json.dumps(manifest).encode("utf-8"))
    part_a = tmp_path / "big.bin.part.0"
    part_a.write_bytes(b"01234")
    part_b = tmp_path / "big.bin.part.1"
    part_b.write_bytes(b"56789")
    pack_client.upload(msrc, folder_id="packdir")
    pack_client.upload(part_a, folder_id="packdir")
    pack_client.upload(part_b, folder_id="packdir")
    pcat = range_util.build_virtual_catalog(pack_client, "packdir")
    assert list(pcat) == ["big.bin"]
    assert pcat["big.bin"].mode == "pack"
    assert pcat["big.bin"].size == 10
    assert pcat["big.bin"].read_range(0, 10) == b"0123456789"

    # A missing pack shard is rejected.
    broken = GatewayClient()
    broken.folders = pack_client.folders
    broken.http_blobs = pack_client.http_blobs
    broken.files_by_id = pack_client.files_by_id
    for key, entry in list(broken.folders["packdir"]["children"].items()):
        if str(entry["name"]).endswith(".part.1"):
            del broken.folders["packdir"]["children"][key]
    with pytest.raises(GofileError, match="Missing pack shard"):
        range_util.build_virtual_catalog(broken, "packdir")


def test_build_virtual_catalog_encrypted_variants(tmp_path: Path) -> None:
    from gofile_tool.transfers.crypto import (
        HEADER_V1_LEN,
        HEADER_V2_LEN,
        MAGIC,
        MAGIC_V2,
        encrypt_file,
    )

    client = GatewayClient()
    src = tmp_path / "secret.txt"
    src.write_bytes(b"top secret payload")
    enc = tmp_path / "secret.txt.gftenc"
    encrypt_file(src, enc, "pw")
    client.upload(enc, folder_id="root1")

    cat = range_util.build_virtual_catalog(client, "root1", passphrase="pw")
    assert "secret.txt" in cat
    assert cat["secret.txt"].mode == "encrypted"
    assert cat["secret.txt"].size == len(b"top secret payload")
    assert cat["secret.txt"].read_range(0, 5) == b"top s"

    # An unrecognizable header is rejected.
    bad = GatewayClient()
    bad_src = tmp_path / "bad.gftenc"
    bad_src.write_bytes(b"NOTMAGIC" + b"\x00" * 64)
    bad.upload(bad_src, folder_id="root1")
    with pytest.raises(GofileError, match="Unrecognized encrypted header"):
        range_util.build_virtual_catalog(bad, "root1", passphrase="pw")

    # Without a key the encrypted artifact stays opaque.
    plain_cat = range_util.build_virtual_catalog(client, "root1")
    assert "secret.txt.gftenc" in plain_cat
    assert plain_cat["secret.txt.gftenc"].mode == "raw"
    assert MAGIC and MAGIC_V2 and HEADER_V1_LEN and HEADER_V2_LEN


def test_http_gateway_serves_listing_ranges_and_auth(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "movie.mp4"
    payload = b"0123456789" * 5
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, body = http_request(host, port, "GET", "/")
        assert status == 200
        assert json.loads(body.decode("utf-8"))["files"][0]["name"] == "movie.mp4"

        status, headers, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == payload
        assert headers["Accept-Ranges"] == "bytes"

        status, headers, body = http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=5-9"}
        )
        assert status == 206 and body == payload[5:10]
        assert headers["Content-Range"] == f"bytes 5-9/{len(payload)}"

        status, _, _ = http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=999-1999"}
        )
        assert status == 416

        status, _, _ = http_request(host, port, "GET", "/missing.mp4")
        assert status == 404

        status, _, body = http_request(host, port, "HEAD", "/movie.mp4")
        assert status == 200 and body == b""
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_bearer_auth(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "f.bin"
    src.write_bytes(b"data")
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0, auth_secret="s3cret")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = http_request(host, port, "GET", "/f.bin")
        assert status == 401
        assert headers["WWW-Authenticate"] == 'Bearer realm="gft-http"'

        status, _, body = http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer s3cret"}
        )
        assert status == 200 and body == b"data"

        status, _, _ = http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer wrong"}
        )
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_head_listing_and_head_range(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "f.bin"
    src.write_bytes(b"0123456789")
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "HEAD", "/")
        assert status == 200 and body == b""

        status, headers, body = http_request(
            host, port, "HEAD", "/f.bin", headers={"Range": "bytes=2-5"}
        )
        assert status == 206 and body == b""
        assert headers["Content-Range"] == "bytes 2-5/10"
    finally:
        server.shutdown()
        server.server_close()


def test_fetch_remote_slice_chunk_boundaries(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"0123456789" * 10
    url = "https://store1.gofile.io/download/x/blob.bin"
    client.http_blobs[url] = payload

    # A 206 response that contains an empty chunk.
    client.get_hook = lambda u, h, kw: (
        FakeResp(206, payload, {}, chunks=[b"", payload[:20]]) if u == url else None
    )
    assert range_util.fetch_remote_slice(client, url, 0, 20) == payload[:20]
    client.get_hook = None

    # A 200 response whose first chunk lies entirely before the requested window.
    client.get_hook = lambda u, h, kw: (
        FakeResp(200, payload, {}, chunks=[payload[:50], b"", payload[50:]]) if u == url else None
    )
    assert range_util.fetch_remote_slice(client, url, 50, 20) == payload[50:70]
    client.get_hook = None

    # A 200 response that is shorter than the requested window.
    client.get_hook = lambda u, h, kw: FakeResp(200, payload[:20], {}, chunks=[payload[:20]])
    assert range_util.fetch_remote_slice(client, url, 0, 40) == payload[:20]
    client.get_hook = None


def test_remote_virtual_file_skips_unrelated_parts(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"0123456789"
    url = "https://store1.gofile.io/download/x/blob.bin"
    client.http_blobs[url] = payload
    vf = range_util.RemoteVirtualFile(
        client,
        name="p.bin",
        size=10,
        mode="pack",
        pack_parts=[
            {"name": "far", "offset": 100, "size": 5, "link": url},
            {"name": "near", "offset": 0, "size": 5, "link": url},
        ],
    )
    assert vf.read_range(0, 5) == payload[:5]


def test_build_virtual_catalog_gftenc_v2(tmp_path: Path) -> None:
    from gofile_tool.transfers.crypto import encrypt_file

    client = GatewayClient()
    src = tmp_path / "v2.txt"
    src.write_bytes(b"v2 encrypted payload")
    enc = tmp_path / "v2.txt.gftenc"
    encrypt_file(src, enc, "pw", kdf="argon2id")
    client.upload(enc, folder_id="root1")

    cat = range_util.build_virtual_catalog(client, "root1", passphrase="pw")
    assert cat["v2.txt"].mode == "encrypted"
    assert cat["v2.txt"].size == len(b"v2 encrypted payload")


def test_http_gateway_upstream_failures_become_status_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = GatewayClient()
    src = tmp_path / "movie.mp4"
    src.write_bytes(b"0123456789")
    client.upload(src, folder_id="root1")
    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == b"0123456789"

        monkeypatch.setattr(
            range_util.RemoteVirtualFile,
            "read_range",
            raiser(GofileError("RATE_LIMIT", "slow")),
        )
        status, headers, _ = http_request(host, port, "GET", "/movie.mp4")
        assert status == 503 and headers.get("Retry-After") == "5"
        status, _, _ = http_request(host, port, "GET", "/movie.mp4", headers={"Range": "bytes=0-3"})
        assert status == 503

        monkeypatch.setattr(
            range_util.RemoteVirtualFile,
            "read_range",
            raiser(GofileError("NETWORK_ERROR", "boom")),
        )
        assert http_request(host, port, "GET", "/movie.mp4")[0] == 502

        monkeypatch.setattr(range_util.RemoteVirtualFile, "read_range", raiser(RuntimeError("bug")))
        status, _, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 500 and b"Gateway request failed" in body

        handler_cls = server.RequestHandlerClass
        stub = handler_cls.__new__(handler_cls)
        stub._responded = True
        stub.close_connection = False
        handler_cls.do_GET(stub)
        assert stub.close_connection is True
    finally:
        server.shutdown()
        server.server_close()
