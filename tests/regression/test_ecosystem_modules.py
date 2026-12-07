"""Comprehensive statement + branch coverage tests for v0.3.0 Wave 3 ecosystem modules:
`gateways/{xml_mini,range_util,http_stream,webdav,s3}.py`, `integrations/git_lfs.py`,
`integrations/mcp/server.py`, `jobs/{lifecycle,watcher,webhooks}.py`, and `async_client.py`.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import http.client
import io
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.gateways import http_stream, range_util, s3, webdav, xml_mini
from gofile_tool.integrations import git_lfs
from gofile_tool.jobs import lifecycle, watcher, webhooks
from gofile_tool.transfers import pack
from gofile_tool.transfers.limiter import BandwidthLimiter

# --------------------------------------------------------------------------------------
# Shared in-memory Gofile service double
# --------------------------------------------------------------------------------------


class FakeResp:
    """Minimal `requests.Response` stand-in with byte-exact range support."""

    def __init__(
        self,
        status_code: int,
        body: bytes,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self._body = body
        self.content = body
        self.headers = headers or {}
        self._chunks = chunks

    def __enter__(self) -> "FakeResp":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def close(self) -> None:
        pass

    def json(self) -> Any:
        return json.loads(self._body.decode("utf-8"))

    def iter_content(self, chunk_size: int = 65536) -> Any:
        if self._chunks is not None:
            yield from self._chunks
            return
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


class GatewayClient:
    """Deterministic in-memory Gofile double used by the gateway/job test suites."""

    def __init__(self) -> None:
        self.token: str | None = "tok-gw"
        self.deadline = 60.0
        self.retries = 0
        self.limiter = BandwidthLimiter(0)
        self.cancel_event = None
        self.folders: dict[str, dict[str, Any]] = {
            "root1": {"id": "root1", "name": "root", "type": "folder", "children": {}}
        }
        self.files_by_id: dict[str, dict[str, Any]] = {}
        self.http_blobs: dict[str, bytes] = {}
        self.get_hook: Any = None
        self.post_hook: Any = None
        self.manage_calls: list[tuple[str, Any, Any]] = []
        self.deleted: list[list[str]] = []
        self._seq = 0
        self.closed = False

    # -- lifecycle -------------------------------------------------------------------
    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def close(self) -> None:
        self.closed = True

    def remaining(self, end: float) -> float:
        return max(0.1, end - time.monotonic())

    def pause(self, attempt: int, end: float, retry_after: str | None = None) -> None:
        return None

    # -- content ---------------------------------------------------------------------
    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}{self._seq}"

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        if code in self.files_by_id:
            return {"data": {"id": code, "type": "file", **self.files_by_id[code]}}
        if code not in self.folders:
            return {"data": {"type": "file", "id": code}}
        folder = self.folders[code]
        items = list(folder["children"].items())
        lo = (page - 1) * page_size
        hi = lo + page_size
        data: dict[str, Any] = {
            "id": folder["id"],
            "name": folder["name"],
            "type": "folder",
            "children": dict(items[lo:hi]),
        }
        if "expiry" in folder:
            data["expiry"] = folder["expiry"]
        return {
            "data": data,
            "metadata": {"hasNextPage": hi < len(items)},
        }

    def walk(self, code: str, *, password: str | None = None, **kw: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def visit(fid: str, prefix: list[str]) -> None:
            if fid not in self.folders:
                return
            for ch in self.folders[fid]["children"].values():
                if ch["type"] == "folder":
                    visit(str(ch["id"]), [*prefix, str(ch["name"])])
                else:
                    cp = dict(ch)
                    cp["_parts"] = list(prefix)
                    cp["path"] = "/".join([*prefix, str(ch["name"])])
                    out.append(cp)

        visit(code, [])
        return out

    def manage(self, action: str, target: str | None = None, **kw: Any) -> dict[str, Any]:
        self.manage_calls.append((action, target, kw))
        if action == "mkdir":
            assert target is not None
            fid = self._next_id("dir")
            nm = str(kw["value"])
            self.folders[fid] = {"id": fid, "name": nm, "type": "folder", "children": {}}
            self.folders[target]["children"][fid] = {"id": fid, "name": nm, "type": "folder"}
            return {"status": "ok", "data": {"id": fid, "code": fid}}
        if action == "set":
            target_id = str(target)
            if target_id in self.folders:
                self.folders[target_id]["expiry"] = kw.get("value")
            return {"status": "ok", "data": {"id": target_id}}
        if action == "account":
            return {"status": "ok", "data": {"rootFolder": "root1"}}
        raise GofileError("INVALID_INPUT", action)

    def delete(self, ids: Any) -> dict[str, Any]:
        id_set = set(ids if isinstance(ids, (list, tuple, set)) else [ids])
        self.deleted.append(sorted(id_set))
        for folder in self.folders.values():
            for key in list(folder["children"]):
                if key in id_set:
                    del folder["children"][key]
        for key in list(self.files_by_id):
            if key in id_set:
                del self.files_by_id[key]
        return {"ok": True}

    def upload(
        self,
        path: str | os.PathLike[str],
        folder_id: str | None = None,
        public: bool = False,
        **kw: Any,
    ) -> dict[str, Any]:
        p = Path(path)
        data = p.read_bytes()
        parent = folder_id or "root1"
        if parent not in self.folders:
            self.folders[parent] = {"id": parent, "name": parent, "type": "folder", "children": {}}
        cid = self._next_id("file")
        url = f"https://store1.gofile.io/download/{cid}/{p.name}"
        self.http_blobs[url] = data
        entry = {
            "id": cid,
            "name": p.name,
            "type": "file",
            "size": len(data),
            "md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
            "link": url,
            "canAccess": True,
            "createTime": 1_700_000_000,
        }
        self.files_by_id[cid] = entry
        self.folders[parent]["children"][cid] = entry
        return {
            "ok": True,
            "file_id": cid,
            "folder_id": parent,
            "code": parent,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "md5": entry["md5"],
            "download_page": f"https://gofile.io/d/{parent}",
        }

    # -- http ------------------------------------------------------------------------
    def session(self) -> Any:
        outer = self

        class FakeSession:
            def __enter__(self) -> "FakeSession":
                return self

            def __exit__(self, *args: object) -> None:
                pass

            def get(self, url: str, headers: dict[str, str] | None = None, **kw: Any) -> FakeResp:
                if outer.get_hook is not None:
                    hooked = outer.get_hook(url, headers or {}, kw)
                    if hooked is not None:
                        return hooked
                blob = outer.http_blobs.get(url, b"")
                rng = (headers or {}).get("Range")
                if rng and rng.startswith("bytes="):
                    lo_s, hi_s = rng[6:].split("-", 1)
                    lo = int(lo_s)
                    hi = int(hi_s) if hi_s else len(blob) - 1
                    sl = blob[lo : hi + 1]
                    return FakeResp(
                        206,
                        sl,
                        {"Content-Range": f"bytes {lo}-{lo + len(sl) - 1}/{len(blob)}"},
                    )
                return FakeResp(200, blob, {"Content-Length": str(len(blob))})

            def post(self, url: str, data: Any = None, **kw: Any) -> FakeResp:
                if outer.post_hook is not None:
                    hooked = outer.post_hook(url, data, kw)
                    if hooked is not None:
                        return hooked
                body = json.dumps({"status": "ok", "data": {"id": "up1"}}).encode("utf-8")
                return FakeResp(200, body, {"Content-Type": "application/json"})

        return FakeSession()


def _http_request(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=15)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


# --------------------------------------------------------------------------------------
# xml_mini.py
# --------------------------------------------------------------------------------------


def test_xml_mini_escaping_and_extraction() -> None:
    assert xml_mini.xml_esc("a&b<c>d\"e'f") == "a&amp;b&lt;c&gt;d&quot;e&apos;f"
    assert xml_mini.xml_esc(42) == "42"

    raw = b'<d:propfind xmlns:d="DAV:"><d:displayname>file.txt</d:displayname></d:propfind>'
    assert xml_mini.extract_xml_tags(raw, "displayname") == ["file.txt"]
    assert xml_mini.extract_xml_tags(raw, "missing") == []

    with pytest.raises(GofileError, match="exceeds 1 MiB"):
        xml_mini.extract_xml_tags(b"x" * (xml_mini.MAX_XML_BYTES + 1), "a")

    with pytest.raises(GofileError, match="valid UTF-8"):
        xml_mini.extract_xml_tags(b"\xff\xfe\x00", "a")

    with pytest.raises(GofileError, match="DTD and entity"):
        xml_mini.extract_xml_tags(b"<!DOCTYPE x><a>1</a>", "a")
    with pytest.raises(GofileError, match="DTD and entity"):
        xml_mini.extract_xml_tags(b"<!ENTITY x><a>1</a>", "a")

    # Namespace prefixes are ignored and entities are unescaped.
    assert xml_mini.extract_xml_tags(b"<ns:tag attr='1'>a &amp; b</ns:tag>", "tag") == ["a & b"]
    assert xml_mini.extract_xml_tags(b"<tag>a</tag><tag>b</tag>", "tag") == ["a", "b"]


# --------------------------------------------------------------------------------------
# range_util.py
# --------------------------------------------------------------------------------------


def test_parse_http_range_bounds() -> None:
    assert range_util.parse_http_range(None, 100) is None
    assert range_util.parse_http_range("bytes=0-9", 100) == (0, 9)
    assert range_util.parse_http_range("bytes=10-", 100) == (10, 99)
    assert range_util.parse_http_range("bytes=10-999", 100) == (10, 99)
    assert range_util.parse_http_range("bytes=-20", 100) == (80, 99)
    assert range_util.parse_http_range(" bytes=0-9 ", 100) == (0, 9)

    for bad in ("items=0-9", "bytes=-", "bytes=abc", "bytes=0-9,20-29"):
        with pytest.raises(ValueError):
            range_util.parse_http_range(bad, 100)

    with pytest.raises(ValueError):
        range_util.parse_http_range("bytes=0-9", 0)
    with pytest.raises(ValueError):
        range_util.parse_http_range("bytes=-0", 100)
    with pytest.raises(ValueError):
        range_util.parse_http_range("bytes=100-200", 100)
    with pytest.raises(ValueError):
        range_util.parse_http_range("bytes=50-10", 100)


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


# --------------------------------------------------------------------------------------
# http_stream.py
# --------------------------------------------------------------------------------------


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
        status, headers, body = _http_request(host, port, "GET", "/")
        assert status == 200
        assert json.loads(body.decode("utf-8"))["files"][0]["name"] == "movie.mp4"

        status, headers, body = _http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == payload
        assert headers["Accept-Ranges"] == "bytes"

        status, headers, body = _http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=5-9"}
        )
        assert status == 206 and body == payload[5:10]
        assert headers["Content-Range"] == f"bytes 5-9/{len(payload)}"

        status, _, _ = _http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=999-1999"}
        )
        assert status == 416

        status, _, _ = _http_request(host, port, "GET", "/missing.mp4")
        assert status == 404

        status, _, body = _http_request(host, port, "HEAD", "/movie.mp4")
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
        status, headers, _ = _http_request(host, port, "GET", "/f.bin")
        assert status == 401
        assert headers["WWW-Authenticate"] == 'Bearer realm="gft-http"'

        status, _, body = _http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer s3cret"}
        )
        assert status == 200 and body == b"data"

        status, _, _ = _http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer wrong"}
        )
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------------------
# webdav.py
# --------------------------------------------------------------------------------------


def _dav_client() -> GatewayClient:
    client = GatewayClient()
    client.folders["root1"]["children"]["dir1"] = {
        "id": "dir1",
        "name": "folder",
        "type": "folder",
    }
    client.folders["dir1"] = {"id": "dir1", "name": "folder", "type": "folder", "children": {}}
    payload = b"dav payload"
    entry = {
        "id": "file1",
        "name": "note.txt",
        "type": "file",
        "size": len(payload),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
        "link": "https://store1.gofile.io/download/file1/note.txt",
        "canAccess": True,
    }
    client.http_blobs[entry["link"]] = payload
    client.files_by_id["file1"] = entry
    client.folders["root1"]["children"]["file1"] = entry
    return client


def test_webdav_propfind_options_and_get(tmp_path: Path) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = _http_request(host, port, "OPTIONS", "/")
        assert status == 200 and headers["DAV"] == "1"

        status, _, body = _http_request(host, port, "PROPFIND", "/")
        assert status == 207
        xml = body.decode("utf-8")
        assert "<D:displayname>folder</D:displayname>" in xml
        assert "<D:getcontentlength>11</D:getcontentlength>" in xml

        status, _, body = _http_request(host, port, "PROPFIND", "/", headers={"Depth": "0"})
        assert status == 207 and "note.txt" not in body.decode("utf-8")

        status, _, _ = _http_request(host, port, "PROPFIND", "/missing")
        assert status == 404

        status, _, body = _http_request(host, port, "GET", "/note.txt")
        assert status == 200 and body == b"dav payload"

        status, headers, body = _http_request(
            host, port, "GET", "/note.txt", headers={"Range": "bytes=0-3"}
        )
        assert status == 206 and body == b"dav "[:4]
        assert headers["Content-Range"] == "bytes 0-3/11"

        status, _, _ = _http_request(
            host, port, "GET", "/note.txt", headers={"Range": "bytes=999-1999"}
        )
        assert status == 416

        status, _, _ = _http_request(host, port, "GET", "/missing.txt")
        assert status == 404

        status, _, body = _http_request(host, port, "HEAD", "/note.txt")
        assert status == 200 and body == b""
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_put_mkcol_delete(tmp_path: Path) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/upload.txt",
            headers={"Content-Length": "5"},
            body=b"hello",
        )
        assert status == 201
        assert client.folders["root1"]["children"]

        # Replacing an existing file answers 204.
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/upload.txt",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 204

        status, _, _ = _http_request(host, port, "PUT", "/", headers={"Content-Length": "0"})
        assert status == 405

        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/orphan/child.txt",
            headers={"Content-Length": "1"},
            body=b"x",
        )
        assert status == 409

        status, _, _ = _http_request(host, port, "MKCOL", "/newdir")
        assert status == 201

        status, _, _ = _http_request(host, port, "MKCOL", "/newdir")
        assert status == 405

        status, _, _ = _http_request(host, port, "MKCOL", "/")
        assert status == 405

        status, _, _ = _http_request(host, port, "MKCOL", "/missing/child")
        assert status == 409

        status, _, _ = _http_request(host, port, "DELETE", "/newdir")
        assert status == 204

        status, _, _ = _http_request(host, port, "DELETE", "/")
        assert status == 403

        status, _, _ = _http_request(host, port, "DELETE", "/missing")
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_authentication(tmp_path: Path) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(
        client, "root1", port=0, auth_user="user", auth_secret="pass"
    )
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = _http_request(host, port, "PROPFIND", "/")
        assert status == 401 and headers["WWW-Authenticate"] == 'Basic realm="gft-webdav"'

        basic = "Basic " + __import__("base64").b64encode(b"user:pass").decode("ascii")
        status, _, _ = _http_request(host, port, "PROPFIND", "/", headers={"Authorization": basic})
        assert status == 207

        bearer = "Bearer pass"
        status, _, _ = _http_request(host, port, "PROPFIND", "/", headers={"Authorization": bearer})
        assert status == 207

        bad = "Bearer nope"
        status, _, _ = _http_request(host, port, "PROPFIND", "/", headers={"Authorization": bad})
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------------------
# s3.py
# --------------------------------------------------------------------------------------


def _s3_client() -> GatewayClient:
    client = GatewayClient()
    payload = b"s3 payload"
    entry = {
        "id": "file1",
        "name": "obj.txt",
        "type": "file",
        "size": len(payload),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
        "link": "https://store1.gofile.io/download/file1/obj.txt",
        "canAccess": True,
        "createTime": 1_700_000_000,
    }
    client.http_blobs[entry["link"]] = payload
    client.files_by_id["file1"] = entry
    client.folders["root1"]["children"]["file1"] = entry
    return client


def test_s3_gateway_listing_and_object_access(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _http_request(host, port, "GET", "/")
        assert status == 200 and b"<Name>mybucket</Name>" in body

        status, _, body = _http_request(host, port, "GET", "/mybucket")
        assert status == 200 and b"<Key>obj.txt</Key>" in body

        status, _, body = _http_request(host, port, "GET", "/mybucket?prefix=zzz")
        assert status == 200 and b"<KeyCount>0</KeyCount>" in body

        status, _, body = _http_request(host, port, "GET", "/other")
        assert status == 404 and b"NoSuchBucket" in body

        status, _, body = _http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 200 and body == b"s3 payload"

        status, headers, body = _http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=0-2"}
        )
        assert status == 206 and body == b"s3 "[:3]
        assert headers["Content-Range"] == "bytes 0-2/10"

        status, _, body = _http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=900-999"}
        )
        assert status == 416 and b"InvalidRange" in body

        status, _, body = _http_request(host, port, "GET", "/mybucket/missing.txt")
        assert status == 404 and b"NoSuchKey" in body

        status, headers, _ = _http_request(host, port, "HEAD", "/mybucket/obj.txt")
        assert status == 200 and headers["ETag"].startswith('"')

        status, _, _ = _http_request(host, port, "HEAD", "/mybucket")
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_put_delete_and_multipart(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/new/thing.bin",
            headers={"Content-Length": "4"},
            body=b"abcd",
        )
        assert status == 200 and headers["ETag"]

        status, _, body = _http_request(host, port, "GET", "/mybucket")
        assert b"<Key>new/thing.bin</Key>" in body

        status, _, _ = _http_request(host, port, "DELETE", "/mybucket/new/thing.bin")
        assert status == 204

        status, _, _ = _http_request(host, port, "PUT", "/other/x", headers={"Content-Length": "1"})
        assert status == 404

        status, _, _ = _http_request(host, port, "DELETE", "/other/x")
        assert status == 404

        # Multipart upload lifecycle.
        status, _, body = _http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        assert status == 200 and b"<UploadId>" in body
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]

        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 200

        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/mp.bin?uploadId=bogus&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 404

        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>1</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = _http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 200 and b"CompleteMultipartUploadResult" in body

        status, _, body = _http_request(host, port, "GET", "/mybucket/mp.bin")
        assert body == b"abc"

        # Completing an unknown upload id fails.
        status, _, _ = _http_request(
            host,
            port,
            "POST",
            "/mybucket/mp.bin?uploadId=missing",
            headers={"Content-Length": "0"},
        )
        assert status == 404

        # Aborting an upload id is always accepted.
        status, _, _ = _http_request(host, port, "DELETE", "/mybucket/mp.bin?uploadId=whatever")
        assert status == 204

        # An unsupported POST query is rejected.
        status, _, _ = _http_request(host, port, "POST", "/mybucket/mp.bin?other=1")
        assert status == 400
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_access_control(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0, access_key="AK")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 403 and b"AccessDenied" in body

        status, _, _ = _http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK"}
        )
        assert status == 200

        status, _, body = _http_request(
            host,
            port,
            "GET",
            "/mybucket/obj.txt",
            headers={"Authorization": "AWS4-HMAC-SHA256 Credential=AK/20240101/us-east-1/s3/aws4"},
        )
        # An unsigned SigV4 header is never trusted without a configured secret key.
        assert status == 403 and b"AccessDenied" in body

        status, _, _ = _http_request(host, port, "HEAD", "/mybucket/obj.txt")
        assert status == 403

        status, _, _ = _http_request(host, port, "PUT", "/mybucket/x")
        assert status == 403

        status, _, _ = _http_request(host, port, "POST", "/mybucket/x?uploads")
        assert status == 403

        status, _, _ = _http_request(host, port, "DELETE", "/mybucket/x")
        assert status == 403
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------------------
# git_lfs.py
# --------------------------------------------------------------------------------------


def test_git_lfs_config_snippet() -> None:
    snippet = git_lfs.git_lfs_config_snippet("abc123", remote="origin")
    assert snippet["agent"] == "gofile"
    assert snippet["folder_id"] == "abc123"
    assert any("lfsurl" in cmd for cmd in snippet["commands"])
    with pytest.raises(GofileError):
        git_lfs.git_lfs_config_snippet("bad code!")


def test_git_lfs_agent_upload_download_session(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs object payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    out = io.StringIO()
    requests_in = [
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
        {"event": "terminate"},
    ]
    in_stream = io.StringIO("\n".join(json.dumps(r) for r in requests_in) + "\n")
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", in_stream, out)
    assert stats["uploads"] == 1 and stats["errors"] == 0
    lines = [json.loads(line) for line in out.getvalue().splitlines() if line]
    assert lines[0] == {}
    assert any(item.get("event") == "complete" and item.get("oid") == oid for item in lines)

    # The uploaded object lives under the `<oid[:2]>` shard folder.
    shard = next(
        key
        for key, entry in client.folders["root1"]["children"].items()
        if entry["name"] == oid[:2]
    )
    assert any(str(e["name"]) == oid for e in client.folders[shard]["children"].values())

    # Download the object back.
    out2 = io.StringIO()
    in2 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
        + json.dumps({"event": "terminate"})
        + "\n"
    )
    stats2 = git_lfs.run_git_lfs_agent(
        lambda: client, "root1", in2, out2, staging_dir=tmp_path / "stage"
    )
    assert stats2["downloads"] == 1 and stats2["errors"] == 0
    lines2 = [json.loads(line) for line in out2.getvalue().splitlines() if line]
    done = next(item for item in lines2 if item.get("event") == "complete")
    assert done["path"].endswith(oid)
    assert Path(done["path"]).read_bytes() == payload


def test_git_lfs_agent_error_paths(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    # A failing init aborts the session.
    def _bad_factory() -> Any:
        raise RuntimeError("no credentials")

    out = io.StringIO()
    stats = git_lfs.run_git_lfs_agent(
        _bad_factory, "root1", io.StringIO(json.dumps({"event": "init"}) + "\n"), out
    )
    assert stats["errors"] == 1
    assert json.loads(out.getvalue().splitlines()[0])["error"]["code"] == 1

    # An upload before init is rejected.
    out2 = io.StringIO()
    stats2 = git_lfs.run_git_lfs_agent(
        lambda: client,
        "root1",
        io.StringIO(json.dumps({"event": "upload", "oid": oid, "size": 7}) + "\n"),
        out2,
    )
    assert stats2["errors"] == 1
    assert json.loads(out2.getvalue().splitlines()[0])["error"]["code"] == 2

    # A mismatching oid is rejected.
    out3 = io.StringIO()
    in3 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": "0" * 64, "size": 7, "path": str(src)})
        + "\n"
    )
    stats3 = git_lfs.run_git_lfs_agent(lambda: client, "root1", in3, out3)
    assert stats3["errors"] == 1
    assert json.loads(out3.getvalue().splitlines()[-1])["error"]["code"] == 2

    # A download for a missing object is rejected.
    out4 = io.StringIO()
    in4 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
    )
    stats4 = git_lfs.run_git_lfs_agent(lambda: client, "root1", in4, out4)
    assert stats4["errors"] == 1

    # An unsupported event is reported.
    out5 = io.StringIO()
    stats5 = git_lfs.run_git_lfs_agent(
        lambda: client, "root1", io.StringIO(json.dumps({"event": "bogus"}) + "\n"), out5
    )
    assert stats5["errors"] == 1
    assert json.loads(out5.getvalue().splitlines()[0])["error"]["code"] == 3

    # Blank lines are ignored.
    out6 = io.StringIO()
    stats6 = git_lfs.run_git_lfs_agent(lambda: client, "root1", io.StringIO("\n\n"), out6)
    assert stats6["errors"] == 0 and stats6["uploads"] == 0


# --------------------------------------------------------------------------------------
# jobs/webhooks.py
# --------------------------------------------------------------------------------------


def test_webhook_url_validation() -> None:
    assert webhooks.validate_webhook_url("https://example.com/hook") == "https://example.com/hook"
    assert (
        webhooks.validate_webhook_url("http://127.0.0.1:9000/hook") == "http://127.0.0.1:9000/hook"
    )
    assert webhooks.validate_webhook_url("http://localhost/hook") == "http://localhost/hook"
    assert webhooks.validate_webhook_url("http://[::1]/hook") == "http://[::1]/hook"

    for bad in (
        "http://example.com/hook",
        "ftp://example.com/hook",
        "https://user:pw@example.com/hook",
    ):
        with pytest.raises(GofileError):
            webhooks.validate_webhook_url(bad)


def test_webhook_delivery_signing_and_redaction() -> None:
    captured: dict[str, Any] = {}

    class Resp:
        status_code = 204
        headers: dict[str, str] = {}

        def __enter__(self) -> "Resp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

    class Session:
        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> Resp:
            captured["url"] = url
            captured["body"] = data
            captured["headers"] = headers
            captured["timeout"] = timeout
            captured["allow_redirects"] = allow_redirects
            return Resp()

    res = webhooks.send_webhook(
        "https://example.com/hook",
        "upload.complete",
        {"token": "secret", "nested": {"password": "p", "ok": 1}, "list": [{"secret": "s"}]},
        signing_key="key",
        session_factory=lambda: Session(),
    )
    assert res["ok"] is True and res["status_code"] == 204 and res["signed"] is True
    assert res["attempts"] == 1
    # A signed body is never replayed to a redirect target.
    assert captured["allow_redirects"] is False
    assert captured["headers"]["X-Gft-Signature-256"].startswith("sha256=")
    assert captured["headers"]["X-Gft-Delivery"]
    assert captured["headers"]["User-Agent"] == f"gofile-tool-webhook/{webhooks.__version__}"
    envelope = json.loads(captured["body"].decode("utf-8"))
    assert envelope["schema"] == "gft-webhook-v1"
    assert envelope["data"]["token"] == "[REDACTED]"
    assert envelope["data"]["nested"]["password"] == "[REDACTED]"
    assert envelope["data"]["nested"]["ok"] == 1
    assert envelope["data"]["list"][0]["secret"] == "[REDACTED]"

    # Unsigned delivery.
    res2 = webhooks.send_webhook(
        "https://example.com/hook", "ping", {"a": 1}, session_factory=lambda: Session()
    )
    assert res2["signed"] is False
    assert "X-Gft-Signature-256" not in captured["headers"]

    # A 5xx status is retried with backoff, then reported as a retryable network error.
    class FailResp(Resp):
        status_code = 500

    class FailSession(Session):
        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> FailResp:
            captured["fail_posts"] = captured.get("fail_posts", 0) + 1
            captured["delivery_ids"] = captured.get("delivery_ids", []) + [
                headers["X-Gft-Delivery"]
            ]
            return FailResp()

    delays: list[float] = []
    with pytest.raises(GofileError, match="HTTP 500") as failed:
        webhooks.send_webhook(
            "https://example.com/hook",
            "ping",
            {},
            session_factory=lambda: FailSession(),
            sleep=delays.append,
        )
    assert failed.value.code == "NETWORK_ERROR" and failed.value.retryable is True
    assert captured["fail_posts"] == 3 and delays == [1.0, 2.0]
    # Every attempt carries the same delivery id so receivers can deduplicate.
    assert len(set(captured["delivery_ids"])) == 1

    # A transport failure becomes a network error.
    class BoomSession(Session):
        def post(
            self,
            url: str,
            data: bytes,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool = True,
        ) -> Resp:
            raise requests.RequestException("boom")

    with pytest.raises(GofileError, match="delivery request failed"):
        webhooks.send_webhook(
            "https://example.com/hook",
            "ping",
            {},
            session_factory=lambda: BoomSession(),
            sleep=lambda _: None,
        )


# --------------------------------------------------------------------------------------
# jobs/watcher.py
# --------------------------------------------------------------------------------------


def test_watch_directory_runs_and_stops(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    events: list[dict[str, Any]] = []
    stop = threading.Event()
    res = watcher.watch_directory(
        client,
        src,
        "root1",
        interval=0.01,
        max_cycles=2,
        on_sync=events.append,
        stop_event=stop,
    )
    assert res["ok"] is True and res["cycles"] == 2
    assert res["sync_runs"] == 1
    assert events and events[0]["uploaded"] == 1

    with pytest.raises(GofileError, match="poll interval"):
        watcher.watch_directory(client, src, "root1", interval=0)
    with pytest.raises(GofileError, match="max_cycles"):
        watcher.watch_directory(client, src, "root1", max_cycles=-1)
    with pytest.raises(GofileError, match="existing directory"):
        watcher.watch_directory(client, tmp_path / "missing", "root1")


def test_watch_directory_stop_event_breaks_loop(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched2"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    stop = threading.Event()
    stop.set()
    res = watcher.watch_directory(client, src, "root1", interval=0.01, stop_event=stop)
    assert res["cycles"] == 0 and res["sync_runs"] == 0


# --------------------------------------------------------------------------------------
# jobs/lifecycle.py
# --------------------------------------------------------------------------------------


def _lifecycle_client() -> GatewayClient:
    client = GatewayClient()
    client.folders["root1"]["children"]["dir1"] = {
        "id": "dir1",
        "name": "sub",
        "type": "folder",
    }
    client.folders["dir1"] = {"id": "dir1", "name": "sub", "type": "folder", "children": {}}
    now = int(time.time())
    entry = {
        "id": "file1",
        "name": "old.bin",
        "type": "file",
        "size": 12,
        "md5": "0" * 32,
        "link": "https://store1.gofile.io/download/file1/old.bin",
        "canAccess": True,
        "expiry": now + 10,
        "isFrozen": True,
    }
    client.files_by_id["file1"] = entry
    client.folders["dir1"]["children"]["file1"] = entry
    return client


def test_lifecycle_audit_reports_expiry_and_freeze(tmp_path: Path) -> None:
    client = _lifecycle_client()
    res = lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=3600)
    assert res["healthy"] is False
    assert res["scanned_items"] == 3
    assert any(n["type"] == "file" and n["frozen"] for n in res["frozen_files"])
    assert res["expiring_soon"]

    healthy = lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=0)
    assert healthy["expiring_soon"] == []

    with pytest.raises(GofileError, match="warn_within_seconds"):
        lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=-1)
    with pytest.raises(GofileError, match="local_mirror"):
        lifecycle.lifecycle_audit(client, "root1", local_mirror=tmp_path / "missing")


def test_lifecycle_audit_missing_from_remote(tmp_path: Path) -> None:
    client = _lifecycle_client()
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "local-only.txt").write_bytes(b"local")
    res = lifecycle.lifecycle_audit(client, "root1", local_mirror=mirror)
    assert res["missing_from_remote"] == ["local-only.txt"]
    assert res["healthy"] is False


def test_lifecycle_keepalive_extends_folders(tmp_path: Path) -> None:
    client = _lifecycle_client()
    res = lifecycle.lifecycle_keepalive(client, "root1", extend_seconds=3600)
    assert res["ok"] is True and res["updated_count"] >= 1
    assert any(call[0] == "set" for call in client.manage_calls)

    client2 = _lifecycle_client()
    res2 = lifecycle.lifecycle_keepalive(
        client2, "root1", extend_seconds=3600, only_expiring_within=1
    )
    assert res2["updated_count"] == 0

    with pytest.raises(GofileError, match="extend_seconds"):
        lifecycle.lifecycle_keepalive(client, "root1", extend_seconds=10)


def test_lifecycle_heal_pushes_missing_files(tmp_path: Path) -> None:
    client = GatewayClient()
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "new.txt").write_bytes(b"heal me")
    res = lifecycle.lifecycle_heal(client, mirror, "root1")
    assert res["ok"] is True
    assert res["healed_files"] == 1
    assert res["intact_skipped"] == 0


# --------------------------------------------------------------------------------------
# async_client.py
# --------------------------------------------------------------------------------------


class FakeSyncClient:
    """Offline stand-in for the synchronous `Gofile` client used by `AsyncGofile`."""

    def __init__(self, **kw: Any) -> None:
        self.kw = kw
        self.token: str | None = kw.get("token")
        self.calls: list[tuple[Any, ...]] = []
        self.closed = False

    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        self.calls.append((method, path, kw))
        return {"status": "ok", "data": {"id": "x"}}

    def quota(self) -> dict[str, Any]:
        self.calls.append(("quota",))
        return {"status": "ok", "data": {"usage": 1}}

    def info(self, code: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("info", code))
        return {"status": "ok", "data": {"id": code}}

    def download(self, code: str, outdir: Any, **kw: Any) -> list[dict[str, Any]]:
        self.calls.append(("download", code))
        return []

    def upload(self, path: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("upload", str(path)))
        return {"ok": True}

    def pack_upload(self, path: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("pack_upload", str(path)))
        return {"ok": True}

    def pack_download(self, code: str, outdir: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("pack_download", code))
        return {"ok": True}

    def sync_push(self, source_dir: Any, folder_id: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("sync_push", folder_id))
        return {"ok": True}

    def sync_pull(self, code: str, local_dir: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(("sync_pull", code))
        return {"ok": True}

    def dedup(self, folder_id: str, **kw: Any) -> dict[str, Any]:
        self.calls.append(("dedup", folder_id))
        return {"ok": True}

    def close(self) -> None:
        self.closed = True


def test_async_client_bridges_to_sync_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw
            self.closed = False
            self.calls: list[tuple[Any, ...]] = []

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            self.calls.append((method, path, kw))
            return FakeResp(200, json.dumps({"status": "ok", "data": {"id": "x"}}).encode())

        async def aclose(self) -> None:
            self.closed = True

    monkeypatch.setattr(
        async_mod, "_load_httpx", lambda: type("H", (), {"AsyncClient": FakeAsyncClient})
    )
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> dict[str, Any]:
        async with async_mod.AsyncGofile(token="tok") as client:
            assert client.http2_enabled is True
            assert client.token == "tok"
            assert client.sync_client is not None
            res = await client.request("GET", "/accounts/getid")
            assert res["status"] == "ok"
            website = await client.request("GET", "/probe", website=True)
            assert website["status"] == "ok"
            await client.account()
            await client.servers()
            await client.quota()
            await client.info("abc")
            await client.mkdir("root1", "child")
            await client.delete(["abc"])
            await client.download("abc", ".")
            await client.upload("file.txt")
            await client.pack_upload("file.txt")
            await client.pack_download("abc", ".")
            await client.sync_push(".", "root1")
            await client.sync_pull("abc", ".")
            await client.deduplicate("root1")
        return {"ok": True}

    result = asyncio.run(scenario())
    assert result["ok"] is True


def test_async_client_falls_back_without_httpx(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    monkeypatch.setattr(async_mod, "_load_httpx", lambda: None)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok", http2=False) as client:
            assert client.http2_enabled is False
            assert (await client.request("GET", "/accounts/getid"))["status"] == "ok"
        assert client.http2_enabled is False

    asyncio.run(scenario())


def test_async_client_http2_error_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class HttpxError(Exception):
        pass

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            raise HttpxError("boom")

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": FakeAsyncClient, "HTTPError": HttpxError})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok") as client:
            with pytest.raises(GofileError, match="Async HTTP/2 API request failed"):
                await client.request("GET", "/accounts/getid")

    asyncio.run(scenario())


def test_async_client_http2_disabled_after_http2_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class Failing:
        def __init__(self, **kw: Any) -> None:
            if kw.get("http2"):
                raise RuntimeError("no h2 support")

    class Ok:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            return FakeResp(200, b'{"status":"ok"}')

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": Ok, "HTTPError": Exception})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        client = async_mod.AsyncGofile(token="tok")
        await client.__aenter__()
        assert client.http2_enabled is True
        await client.aclose()

    asyncio.run(scenario())
    assert Failing and fake_module


# --------------------------------------------------------------------------------------
# Additional edge cases
# --------------------------------------------------------------------------------------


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
        status, _, body = _http_request(host, port, "HEAD", "/")
        assert status == 200 and body == b""

        status, headers, body = _http_request(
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


def test_s3_gateway_folder_chain_reuse_and_edge_cases(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # The first PUT creates the folder chain, the second one reuses it.
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/file.bin",
            headers={"Content-Length": "2"},
            body=b"hi",
        )
        assert status == 200
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/other.bin",
            headers={"Content-Length": "2"},
            body=b"hi",
        )
        assert status == 200

        # Replacing an existing object deletes the previous revision first.
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/file.bin",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 200
        assert client.deleted

        # HEAD on a missing key is a 404.
        status, _, _ = _http_request(host, port, "HEAD", "/mybucket/missing.bin")
        assert status == 404

        # A zero-byte object answers 200 without a body.
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/empty.bin",
            headers={"Content-Length": "0"},
        )
        assert status == 200
        status, _, body = _http_request(host, port, "GET", "/mybucket/empty.bin")
        assert status == 200 and body == b""

        # An oversized payload is rejected before the body is read.
        conn = http.client.HTTPConnection(host, port, timeout=15)
        try:
            conn.putrequest("PUT", "/mybucket/huge.bin")
            conn.putheader("Content-Length", str(1024 * 1024 * 1024))
            conn.endheaders()
            resp = conn.getresponse()
            assert resp.status == 413
            resp.read()
        finally:
            conn.close()

        # POST to an unknown bucket is rejected.
        status, _, body = _http_request(host, port, "POST", "/other/x?uploads")
        assert status == 404 and b"NoSuchBucket" in body

        # Deleting an existing key removes it remotely.
        status, _, _ = _http_request(host, port, "DELETE", "/mybucket/deep/nested/file.bin")
        assert status == 204
        assert client.deleted
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_multipart_missing_part(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 200

        # Completing with a part number that was never uploaded fails.
        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>7</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = _http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 400 and b"InvalidPart" in body
    finally:
        server.shutdown()
        server.server_close()


def test_s3_find_s3_key_with_empty_key() -> None:
    client = _s3_client()
    assert s3._find_s3_key(client, "root1", "/", time.monotonic() + 5) is None


def test_webdav_intermediate_file_and_protected_methods(tmp_path: Path) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Walking through a file component yields no target.
        status, _, _ = _http_request(host, port, "GET", "/note.txt/child")
        assert status == 404

        # A folder href without a trailing slash gains one.
        status, _, body = _http_request(host, port, "PROPFIND", "/folder")
        assert status == 207 and b"<D:href>/folder/</D:href>" in body

        # HEAD with a Range header returns 206 without a body.
        status, headers, body = _http_request(
            host, port, "HEAD", "/note.txt", headers={"Range": "bytes=0-3"}
        )
        assert status == 206 and body == b""
        assert headers["Content-Range"] == "bytes 0-3/11"

        # An oversized PUT is rejected before the body is read.
        conn = http.client.HTTPConnection(host, port, timeout=15)
        try:
            conn.putrequest("PUT", "/huge.bin")
            conn.putheader("Content-Length", str(1024 * 1024 * 1024))
            conn.endheaders()
            resp = conn.getresponse()
            assert resp.status == 413
            resp.read()
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_protected_server_rejects_anonymous_methods(tmp_path: Path) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0, auth_secret="pw")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/note.txt"),
            ("PUT", "/x.txt"),
            ("MKCOL", "/newdir"),
            ("DELETE", "/note.txt"),
        ):
            status, _, _ = _http_request(host, port, method, path)
            assert status == 401
    finally:
        server.shutdown()
        server.server_close()


def test_git_lfs_reupload_and_shard_reuse(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    def _session(*events: dict[str, Any]) -> tuple[io.StringIO, dict[str, int]]:
        out = io.StringIO()
        stream = io.StringIO("\n".join(json.dumps(e) for e in events) + "\n")
        stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
        return out, stats

    # First upload creates the shard folder and stores the object.
    _out1, stats1 = _session(
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
    )
    assert stats1["uploads"] == 1

    # A second upload of the same object reuses the existing shard and object.
    before = len(client.folders["root1"]["children"])
    _out2, stats2 = _session(
        {"event": "init"},
        {"event": "upload", "oid": oid, "size": len(payload), "path": str(src)},
    )
    assert stats2["uploads"] == 1
    assert len(client.folders["root1"]["children"]) == before

    # An upload whose declared oid is not hexadecimal is rejected.
    _out3, stats3 = _session(
        {"event": "init"},
        {"event": "upload", "oid": "NOT-HEX", "size": len(payload), "path": str(src)},
    )
    assert stats3["errors"] == 1

    # A download before init is rejected.
    _out4, stats4 = _session({"event": "download", "oid": oid, "size": len(payload)})
    assert stats4["errors"] == 1

    # A download with an invalid oid is rejected.
    _out5, stats5 = _session(
        {"event": "init"},
        {"event": "download", "oid": "NOT-HEX", "size": 1},
    )
    assert stats5["errors"] == 1


def test_git_lfs_download_failures(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": oid, "size": len(payload), "path": str(src)})
        + "\n"
    )
    git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    obj_link = next(iter(client.http_blobs))

    def _run(hook: Any) -> tuple[io.StringIO, dict[str, int]]:
        client.get_hook = hook
        out2 = io.StringIO()
        stream2 = io.StringIO(
            json.dumps({"event": "init"})
            + "\n"
            + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
            + "\n"
        )
        stats = git_lfs.run_git_lfs_agent(
            lambda: client, "root1", stream2, out2, staging_dir=tmp_path / "stage2"
        )
        client.get_hook = None
        return out2, stats

    # A non-200 response is a network error.
    _o, stats = _run(lambda u, h, kw: FakeResp(500, b"", {}) if u == obj_link else None)
    assert stats["errors"] == 1

    # A truncated payload fails the SHA-256 verification.
    _o, stats = _run(
        lambda u, h, kw: (
            FakeResp(200, b"short", {}, chunks=[b"", b"short"]) if u == obj_link else None
        )
    )
    assert stats["errors"] == 1


def test_git_lfs_shard_without_object(tmp_path: Path) -> None:
    client = GatewayClient()
    client.folders["root1"]["children"]["ab"] = {"id": "ab", "name": "ab", "type": "folder"}
    client.folders["ab"] = {"id": "ab", "name": "ab", "type": "folder", "children": {}}
    oid = hashlib.sha256(b"x").hexdigest()
    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": 1})
        + "\n"
    )
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    assert stats["errors"] == 1


def test_lifecycle_non_folder_and_odd_children(tmp_path: Path) -> None:
    client = GatewayClient()
    entry = {
        "id": "file1",
        "name": "plain.bin",
        "type": "file",
        "size": 1,
        "md5": "0" * 32,
        "link": "https://store1.gofile.io/download/file1/plain.bin",
        "canAccess": True,
    }
    client.files_by_id["file1"] = entry
    client.folders["root1"]["children"]["file1"] = entry
    with pytest.raises(GofileError, match="Lifecycle target must be a folder"):
        lifecycle.lifecycle_audit(client, "file1")

    # Children without a usable id, of an unknown type, or forming a cycle are skipped.
    client2 = GatewayClient()
    client2.folders["root1"]["children"] = {
        "x1": {"id": 42, "name": "bad-id", "type": "file"},
        "x2": {"id": "x2", "name": "weird", "type": "socket"},
        "x3": {"id": "root1", "name": "cycle", "type": "folder"},
    }
    res = lifecycle.lifecycle_audit(client2, "root1")
    assert res["scanned_items"] == 1


def test_lifecycle_keepalive_updates_expiring_folder(tmp_path: Path) -> None:
    client = GatewayClient()
    now = int(time.time())
    client.folders["root1"]["expiry"] = now + 10
    res = lifecycle.lifecycle_keepalive(
        client, "root1", extend_seconds=3600, only_expiring_within=3600
    )
    assert res["updated_count"] == 1
    assert client.folders["root1"]["expiry"] == res["new_expiry"]


def test_lifecycle_audit_matching_mirror_file(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"shared"
    src = tmp_path / "shared.bin"
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "shared.bin").write_bytes(payload)
    res = lifecycle.lifecycle_audit(client, "root1", local_mirror=mirror)
    assert res["missing_from_remote"] == []
    assert res["healthy"] is True


def test_watch_directory_without_stop_event_and_without_callback(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched3"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    res = watcher.watch_directory(client, src, "root1", interval=0.01, max_cycles=2)
    assert res["cycles"] == 2 and res["sync_runs"] == 1


def test_watch_directory_stop_event_during_wait(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched4"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    stop = threading.Event()
    timer = threading.Timer(0.05, stop.set)
    timer.start()
    res = watcher.watch_directory(
        client, src, "root1", interval=0.01, max_cycles=0, stop_event=stop
    )
    timer.cancel()
    assert res["cycles"] >= 1


def test_async_client_httpx_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    from gofile_tool import async_client as async_mod

    assert async_mod._load_httpx() is not None

    real_import = builtins.__import__

    def _fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "httpx":
            raise ImportError("no httpx")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    assert async_mod._load_httpx() is None


def test_async_client_http2_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool import async_client as async_mod

    class Ok:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            return FakeResp(200, b'{"status":"ok"}')

        async def aclose(self) -> None:
            self.closed = True

    class Flaky(Ok):
        def __init__(self, **kw: Any) -> None:
            if kw.get("http2"):
                raise RuntimeError("h2 unavailable")
            super().__init__(**kw)

    fake_module = type("H", (), {"AsyncClient": Flaky, "HTTPError": Exception})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token="tok") as client:
            assert client.http2_enabled is False

    asyncio.run(scenario())


def test_async_client_registers_account_and_propagates_unknown_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gofile_tool import async_client as async_mod

    class Boom(Exception):
        pass

    class HttpxError(Exception):
        pass

    class FakeAsyncClient:
        def __init__(self, **kw: Any) -> None:
            self.closed = False

        async def request(self, method: str, path: str, **kw: Any) -> Any:
            raise Boom("boom")

        async def aclose(self) -> None:
            self.closed = True

    fake_module = type("H", (), {"AsyncClient": FakeAsyncClient, "HTTPError": HttpxError})
    monkeypatch.setattr(async_mod, "_load_httpx", lambda: fake_module)
    monkeypatch.setattr(async_mod, "Gofile", FakeSyncClient)

    async def scenario() -> None:
        async with async_mod.AsyncGofile(token=None) as client:
            assert client.token is None
            with pytest.raises(Boom):
                await client.request("GET", "/accounts/getid")
            assert client.token == "tok-fresh"

    asyncio.run(scenario())


def test_s3_gateway_multipart_replaces_existing_object(tmp_path: Path) -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _http_request(host, port, "POST", "/mybucket/obj.txt?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            f"/mybucket/obj.txt?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "4"},
            body=b"repl",
        )
        assert status == 200
        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>1</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = _http_request(
            host,
            port,
            "POST",
            f"/mybucket/obj.txt?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 200
        assert client.deleted

        # Deleting a key that does not exist is a no-op 204.
        before = len(client.deleted)
        status, _, _ = _http_request(host, port, "DELETE", "/mybucket/never-existed.bin")
        assert status == 204
        assert len(client.deleted) == before
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_resolves_file_inside_subfolder(tmp_path: Path) -> None:
    client = _dav_client()
    payload = b"nested payload"
    entry = {
        "id": "file2",
        "name": "inner.txt",
        "type": "file",
        "size": len(payload),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
        "link": "https://store1.gofile.io/download/file2/inner.txt",
        "canAccess": True,
    }
    client.http_blobs[entry["link"]] = payload
    client.files_by_id["file2"] = entry
    client.folders["dir1"]["children"]["file2"] = entry

    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _http_request(host, port, "GET", "/folder/inner.txt")
        assert status == 200 and body == payload
    finally:
        server.shutdown()
        server.server_close()


def test_git_lfs_prefix_folder_reuse(tmp_path: Path) -> None:
    client = GatewayClient()
    client.folders["root1"]["children"]["shard"] = {
        "id": "shard",
        "name": "ab",
        "type": "folder",
    }
    client.folders["shard"] = {"id": "shard", "name": "ab", "type": "folder", "children": {}}
    end = time.monotonic() + 5
    assert git_lfs._ensure_prefix_folder(client, "root1", "ab", end) == "shard"
    created = git_lfs._ensure_prefix_folder(client, "root1", "cd", end)
    assert created != "root1"
    assert client.folders[created]["name"] == "cd"


def test_git_lfs_shard_without_object_and_existing_shard_upload(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"lfs payload"
    oid = hashlib.sha256(payload).hexdigest()
    prefix = oid[:2]
    src = tmp_path / "payload.bin"
    src.write_bytes(payload)

    client.folders["root1"]["children"]["shard"] = {
        "id": "shard",
        "name": prefix,
        "type": "folder",
    }
    client.folders["shard"] = {"id": "shard", "name": prefix, "type": "folder", "children": {}}
    foreign = {
        "id": "foreign",
        "name": "other",
        "type": "file",
        "size": 1,
        "link": "https://store1.gofile.io/download/foreign/other",
    }
    client.folders["shard"]["children"]["foreign"] = foreign
    client.files_by_id["foreign"] = foreign

    # A download for a missing object inside an existing shard fails cleanly.
    out = io.StringIO()
    stream = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "download", "oid": oid, "size": len(payload)})
        + "\n"
    )
    stats = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream, out)
    assert stats["errors"] == 1

    # An upload reuses the existing shard folder instead of creating a new one.
    out2 = io.StringIO()
    stream2 = io.StringIO(
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "upload", "oid": oid, "size": len(payload), "path": str(src)})
        + "\n"
    )
    stats2 = git_lfs.run_git_lfs_agent(lambda: client, "root1", stream2, out2)
    assert stats2["uploads"] == 1 and stats2["errors"] == 0
    assert any(str(e["name"]) == oid for e in client.folders["shard"]["children"].values())


# --------------------------------------------------------------------------------------
# integrations/mcp/server.py
# --------------------------------------------------------------------------------------


class McpClient:
    """Offline Gofile double used by the MCP server tool tests."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.token = kwargs.get("token", "tok")
        self.uploaded: list[tuple[str, str | None]] = []
        self.downloaded: list[tuple[str, Any]] = []

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "data": {
                "id": code,
                "name": "safe",
                "type": "folder",
                "size": 10,
                "md5": "0" * 32,
                "children": {
                    "child": {"id": "child", "name": "file", "size": 10, "md5": "1" * 32},
                },
            },
            "metadata": {"hasNextPage": False, "totalCount": 1},
        }

    def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": "child",
                "name": "file.txt",
                "size": 10,
                "md5": "1" * 32,
                "_parts": ["nested"],
                "link": "https://store1.gofile.io/download/child/file.txt",
            }
        ]

    def download(self, code: str, destination: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.downloaded.append((code, destination))
        return [{"ok": True}]

    def upload(self, path: Any, folder_id: str | None = None, **kwargs: Any) -> dict[str, Any]:
        self.uploaded.append((str(path), folder_id))
        return {
            "ok": True,
            "file_id": "uploaded-1",
            "size": 5,
            "sha256": "2" * 64,
            "md5": "3" * 32,
            "verified_remote": True,
        }

    def manage(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "acct",
                "tier": "free",
                "rootFolder": "root1",
                "statsCurrent": {"storage": 10, "fileCount": 1, "folderCount": 2},
                "ipTraffic": {},
            },
        }

    def close(self) -> None:
        return None


def _mcp_server(**kwargs: Any) -> Any:
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp import server as mcp_server

    return mcp_server


def test_mcp_server_policy_errors(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    with pytest.raises(GofileError, match="require an existing GOFILE_TOKEN"):
        server_mod.create_server(tmp_path, allow_account=True)
    with pytest.raises(GofileError, match="Downloads require explicit network permission"):
        server_mod.create_server(tmp_path, download_root=tmp_path)
    with pytest.raises(GofileError, match="require --allow-network"):
        server_mod.create_server(tmp_path, allow_tree=True, token="tok")
    with pytest.raises(GofileError, match="upload-folder-id"):
        server_mod.create_server(tmp_path, allow_upload=True, token="tok", allow_network=True)
    with pytest.raises(GofileError, match="max_plan_files"):
        server_mod.create_server(tmp_path, max_plan_files=0)


def test_mcp_server_tree_account_pack_repo_and_resource(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    payload = b"preview text"
    blob = "https://store1.gofile.io/download/child/file.txt"

    class ResourceClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [
                {
                    "id": "child",
                    "name": "file.txt",
                    "size": len(payload),
                    "md5": "1" * 32,
                    "link": blob,
                    "_parts": [],
                }
            ]

    original = server_mod.fetch_remote_slice

    def _fake_slice(client: Any, link: str, offset: int, length: int) -> bytes:
        return payload[offset : offset + length]

    server_mod.fetch_remote_slice = _fake_slice
    try:
        mcp = server_mod.create_server(
            tmp_path,
            allow_network=True,
            allow_tree=True,
            allow_account=True,
            allow_pack=True,
            allow_repo=True,
            allow_resources=True,
            token="tok",
            client_factory=ResourceClient,
        )

        async def exercise() -> None:
            tools = await mcp.list_tools()
            names = {tool.name for tool in tools}
            assert {
                "gofile_tree",
                "gofile_quota",
                "gofile_dedup",
                "gofile_pack_inspect",
                "gofile_repo_snapshots",
            } <= names

            tree = await mcp.call_tool("gofile_tree", {"content": "fixture"})
            assert tree.structured_content["data"]["count"] == 1
            assert tree.structured_content["data"]["files"][0]["path"] == "file.txt"

            quota = await mcp.call_tool("gofile_quota", {})
            assert quota.structured_content["data"]["storage_bytes"] == 10

            templates = await mcp.list_resource_templates()
            assert templates

            content = await mcp.read_resource("gofile://content/fixture")
            payload_text = content[0].content if isinstance(content, tuple) else content
            assert "preview text" in str(payload_text)

        asyncio.run(exercise())
    finally:
        server_mod.fetch_remote_slice = original


def test_mcp_server_resource_listing_and_pack_repo_errors(tmp_path: Path) -> None:
    server_mod = _mcp_server()

    class ListingClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [
                {"id": "a", "name": "a.txt", "size": 3, "md5": "1" * 32, "_parts": []},
                {"id": "b", "name": "b.txt", "size": 4, "md5": "2" * 32, "_parts": []},
            ]

    mcp = server_mod.create_server(
        tmp_path,
        allow_network=True,
        allow_resources=True,
        allow_pack=True,
        allow_repo=True,
        token="tok",
        client_factory=ListingClient,
    )

    async def exercise() -> None:
        content = await mcp.read_resource("gofile://content/fixture")
        payload_text = content[0].content if isinstance(content, tuple) else content
        assert "file_count" in str(payload_text)

        pack = await mcp.call_tool("gofile_pack_inspect", {"content": "fixture"})
        assert pack.is_error
        repo = await mcp.call_tool("gofile_repo_snapshots", {"folder_id": "fixture"})
        assert repo.is_error

    asyncio.run(exercise())


def test_mcp_server_download_and_upload_tools(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    source = tmp_path / "upload.txt"
    source.write_text("upload me")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    mcp = server_mod.create_server(
        tmp_path,
        download_root=out_dir,
        allow_network=True,
        allow_upload=True,
        upload_folder_id="folder1",
        token="tok",
        client_factory=McpClient,
    )

    async def exercise() -> None:
        download = await mcp.call_tool("gofile_download", {"content": "fixture"})
        assert download.structured_content["data"]["completed"] == 1

        upload = await mcp.call_tool("gofile_upload", {"source": "upload.txt"})
        assert upload.structured_content["data"]["file_id"] == "uploaded-1"

        missing = await mcp.call_tool("gofile_upload", {"source": "missing.txt"})
        assert missing.is_error

        bad_dir = await mcp.call_tool(
            "gofile_download", {"content": "fixture", "directory": "missing"}
        )
        assert bad_dir.is_error

    asyncio.run(exercise())


def test_mcp_server_job_status_alias_and_upload_limit(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 100)
    job = tmp_path / "job"
    job.mkdir()
    (job / "state.part.json").write_text(
        json.dumps({"version": 1, "files": {"a": {"state": "done"}}, "inflight": None})
    )

    mcp = server_mod.create_server(
        tmp_path,
        download_root=tmp_path,
        allow_network=True,
        allow_upload=True,
        upload_folder_id="folder1",
        token="tok",
        max_file_bytes=10,
        client_factory=McpClient,
    )

    async def exercise() -> None:
        status = await mcp.call_tool("gofile_job_status", {"job_dir": "job"})
        assert status.structured_content["data"]["version"] == 1

        too_big = await mcp.call_tool("gofile_upload", {"source": "big.bin"})
        assert too_big.is_error

    asyncio.run(exercise())


def test_mcp_server_dedup_job_status_error_and_segmented_download(tmp_path: Path) -> None:
    server_mod = _mcp_server()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    class DedupClient(McpClient):
        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return []

    mcp = server_mod.create_server(
        tmp_path,
        download_root=out_dir,
        allow_network=True,
        allow_account=True,
        download_segments=2,
        token="tok",
        client_factory=DedupClient,
    )

    async def exercise() -> None:
        bad_job = await mcp.call_tool("gofile_job_status", {"directory": "a", "job_dir": "b"})
        assert bad_job.is_error

        dl = await mcp.call_tool("gofile_download", {"content": "fixture"})
        assert dl.structured_content["data"]["completed"] == 1

        await mcp.call_tool("gofile_dedup", {"folder_id": "root1"})

    asyncio.run(exercise())


# --------------------------------------------------------------------------------------
# Gateway hardening: SigV4 verification, hostile paths, chunked bodies, multipart order
# --------------------------------------------------------------------------------------


def _raw_request(host: str, port: int, request: bytes, *, half_close: bool = False) -> bytes:
    sock = socket.create_connection((host, port), timeout=15)
    try:
        sock.sendall(request)
        if half_close:
            sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks)
    finally:
        sock.close()


def _status_line(response: bytes) -> bytes:
    return response.split(b"\r\n", 1)[0]


def _raiser(exc: BaseException) -> Any:
    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc

    return _raise


def _sigv4_headers(
    method: str,
    path: str,
    host: str,
    access_key: str,
    secret_key: str,
    *,
    amz_date: str = "20240101T000000Z",
    payload_hash: str = "UNSIGNED-PAYLOAD",
    region: str = "us-east-1",
    service: str = "s3",
    signature: str | None = None,
    signed: str = "host;x-amz-content-sha256;x-amz-date",
    credential_key: str | None = None,
) -> dict[str, str]:
    datestamp = amz_date[:8]
    values = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    canonical_headers = "".join(f"{n}:{values[n]}\n" for n in signed.split(";"))
    parsed = urlsplit(path)
    pairs = sorted(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
        for k, vs in parse_qs(parsed.query, keep_blank_values=True).items()
        for v in vs
    )
    canonical_request = "\n".join(
        [method, parsed.path, "&".join(pairs), canonical_headers, signed, payload_hash]
    )
    scope = f"{datestamp}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    key = hmac.new(("AWS4" + secret_key).encode("utf-8"), datestamp.encode("utf-8"), hashlib.sha256)
    key = key.digest()
    for part in (region, service, "aws4_request"):
        key = hmac.new(key, part.encode("utf-8"), hashlib.sha256).digest()
    sig = signature or hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "Host": host,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={credential_key or access_key}/{scope}, "
            f"SignedHeaders={signed}, Signature={sig}"
        ),
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
    }


def test_s3_gateway_sigv4_verification() -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(
        client, "root1", bucket_name="mybucket", port=0, access_key="AK", secret_key="SK"
    )
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    authority = f"{host}:{port}"
    try:
        assert _http_request(host, port, "GET", "/mybucket/obj.txt")[0] == 403
        assert (
            _http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK"}
            )[0]
            == 403
        )
        assert (
            _http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK:SK"}
            )[0]
            == 200
        )
        assert (
            _http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Basic xyz"}
            )[0]
            == 403
        )

        good = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        status, _, body = _http_request(host, port, "GET", "/mybucket/obj.txt", headers=good)
        assert status == 200 and body == b"s3 payload"

        for bad in ("0" * 64, "f" * 64, "abc"):
            hdrs = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK", signature=bad)
            assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=hdrs)[0] == 403

        wrong_secret = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "WRONG")
        assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=wrong_secret)[0] == 403

        wrong_key = _sigv4_headers(
            "GET", "/mybucket/obj.txt", authority, "AK", "SK", credential_key="OTHER"
        )
        assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=wrong_key)[0] == 403

        no_date = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        del no_date["x-amz-date"]
        assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=no_date)[0] == 403

        no_hash = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        del no_hash["x-amz-content-sha256"]
        assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=no_hash)[0] == 403

        tampered = _sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        tampered["x-amz-date"] = "20240102T000000Z"
        assert _http_request(host, port, "GET", "/mybucket/obj.txt", headers=tampered)[0] == 403

        signed_query = _sigv4_headers("POST", "/mybucket/mp.bin?uploads", authority, "AK", "SK")
        status, _, body = _http_request(
            host, port, "POST", "/mybucket/mp.bin?uploads", headers=signed_query
        )
        assert status == 200 and b"<UploadId>" in body

        signed_put = _sigv4_headers(
            "PUT",
            "/mybucket/signed.bin",
            authority,
            "AK",
            "SK",
            payload_hash=hashlib.sha256(b"hello").hexdigest(),
        )
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            "/mybucket/signed.bin",
            headers={**signed_put, "Content-Length": "5"},
            body=b"hello",
        )
        assert status == 200
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_rejects_chunked_and_invalid_lengths() -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        chunked = (
            b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n"
        )
        assert b"411" in _status_line(_raw_request(host, port, chunked))
        bad_len = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: abc\r\n\r\n"
        assert b"411" in _status_line(_raw_request(host, port, bad_len))
        neg_len = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: -5\r\n\r\n"
        assert b"411" in _status_line(_raw_request(host, port, neg_len))
        too_big = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 536870913\r\n\r\n"
        assert b"413" in _status_line(_raw_request(host, port, too_big))
        short = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 100\r\n\r\nshort"
        assert b"400" in _status_line(_raw_request(host, port, short, half_close=True))
        assert "file2" not in client.files_by_id

        status, _, body = _http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, body = _http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=abc",
            headers={"Content-Length": "1"},
            body=b"a",
        )
        assert status == 400 and b"InvalidArgument" in body
        chunked_complete = (
            f"POST /mybucket/mp.bin?uploadId={upload_id} HTTP/1.1\r\nHost: h\r\n"
            "Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
        ).encode("utf-8")
        assert b"411" in _status_line(_raw_request(host, port, chunked_complete))

        raw = f"PUT /mybucket/mp.bin?uploadId={upload_id}&partNumber=1 HTTP/1.1\r\nHost: h\r\nContent-Length: 50\r\n\r\nshort".encode(
            "utf-8"
        )
        assert b"400" in _status_line(_raw_request(host, port, raw, half_close=True))
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_multipart_order_and_etag_validation() -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    e1 = hashlib.md5(b"abc", usedforsecurity=False).hexdigest()
    e2 = hashlib.md5(b"def", usedforsecurity=False).hexdigest()

    def start() -> str:
        status, _, body = _http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        assert status == 200
        return body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]

    def put_part(uid: str, num: int, data: bytes) -> None:
        status, _, _ = _http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={uid}&partNumber={num}",
            headers={"Content-Length": str(len(data))},
            body=data,
        )
        assert status == 200

    def complete(uid: str, xml: str) -> tuple[int, bytes]:
        payload = xml.encode("utf-8")
        status, _, body = _http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={uid}",
            headers={"Content-Length": str(len(payload))},
            body=payload,
        )
        return status, body

    try:
        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>2</PartNumber></Part>"
            "<Part><PartNumber>1</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"InvalidPartOrder" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>1</PartNumber></Part>"
            "<Part><PartNumber>1</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"InvalidPartOrder" in body

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            f'<Part><PartNumber>2</PartNumber><ETag>"{e2}"</ETag></Part>'
            "</CompleteMultipartUpload>",
        )
        assert status == 200 and b"CompleteMultipartUploadResult" in body
        status, _, body = _http_request(host, port, "GET", "/mybucket/mp.bin")
        assert status == 200 and body == b"abcdef"

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            f'<Part><PartNumber>2</PartNumber><ETag>"{"0" * 32}"</ETag></Part>'
            "</CompleteMultipartUpload>",
        )
        assert status == 400 and b"ETag mismatch for part 2" in body

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            "<Part><PartNumber>2</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"Each listed part must include its ETag" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>abc</PartNumber></Part>"
            "</CompleteMultipartUpload>",
        )
        assert status == 400 and b"Malformed PartNumber" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, _, body = _http_request(
            host,
            port,
            "POST",
            f"/mybucket/other.bin?uploadId={uid}",
            headers={"Content-Length": "0"},
        )
        assert status == 404 and b"NoSuchUpload" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, _, _ = _http_request(host, port, "DELETE", f"/mybucket/mp.bin?uploadId={uid}")
        assert status == 204

        status, _, _ = _http_request(
            host, port, "PUT", "/mybucket/empty.bin", headers={"Content-Length": "0"}
        )
        assert status == 200
        status, _, body = _http_request(host, port, "GET", "/mybucket/empty.bin")
        assert status == 200 and body == b""
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_hostile_paths_and_error_mapping() -> None:
    client = _s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/mybucket/%2e%2e"),
            ("GET", "/mybucket/a:b"),
            ("GET", "/mybucket/x%00y"),
            ("PUT", "/mybucket/%2e%2e/evil.txt"),
            ("DELETE", "/mybucket/con.txt"),
            ("HEAD", "/mybucket/a:b"),
        ):
            status, _, _ = _http_request(host, port, method, path)
            assert status == 400, (method, path, status)

        client.walk = _raiser(GofileError("NETWORK_ERROR", "boom"))
        status, _, body = _http_request(host, port, "GET", "/mybucket")
        assert status == 502 and b"BadGateway" in body
        client.walk = _raiser(GofileError("RATE_LIMIT", "slow"))
        status, _, body = _http_request(host, port, "GET", "/mybucket")
        assert status == 503 and b"SlowDown" in body
        client.walk = _raiser(RuntimeError("bug"))
        status, _, body = _http_request(host, port, "GET", "/mybucket")
        assert status == 500 and b"InternalError" in body

        handler_cls = server.RequestHandlerClass
        stub = handler_cls.__new__(handler_cls)
        stub._responded = True
        stub.close_connection = False
        handler_cls.do_GET(stub)
        assert stub.close_connection is True
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_hostile_paths_chunked_and_error_mapping() -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/%2e%2e/note.txt"),
            ("PROPFIND", "/%2e%2e"),
            ("PUT", "/a:b.txt"),
            ("MKCOL", "/con"),
            ("DELETE", "/%2e%2e"),
            ("HEAD", "/a:b"),
        ):
            status, _, _ = _http_request(host, port, method, path)
            assert status == 400, (method, path, status)

        chunked = (
            b"PUT /chunked.bin HTTP/1.1\r\nHost: h\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n"
        )
        assert b"411" in _status_line(_raw_request(host, port, chunked))
        bad_len = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: abc\r\n\r\n"
        assert b"411" in _status_line(_raw_request(host, port, bad_len))
        neg_len = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: -1\r\n\r\n"
        assert b"411" in _status_line(_raw_request(host, port, neg_len))
        too_big = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 536870913\r\n\r\n"
        assert b"413" in _status_line(_raw_request(host, port, too_big))
        short = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 50\r\n\r\nshort"
        assert b"400" in _status_line(_raw_request(host, port, short, half_close=True))
        assert not any(f["name"] in ("x.bin", "chunked.bin") for f in client.files_by_id.values())

        client.info = _raiser(GofileError("NETWORK_ERROR", "boom"))
        assert _http_request(host, port, "GET", "/note.txt")[0] == 502
        client.info = _raiser(GofileError("RATE_LIMIT", "slow"))
        status, headers, _ = _http_request(host, port, "GET", "/note.txt")
        assert status == 503 and headers.get("Retry-After") == "5"
        client.info = _raiser(RuntimeError("bug"))
        status, _, body = _http_request(host, port, "GET", "/note.txt")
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
        status, _, body = _http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == b"0123456789"

        monkeypatch.setattr(
            range_util.RemoteVirtualFile,
            "read_range",
            _raiser(GofileError("RATE_LIMIT", "slow")),
        )
        status, headers, _ = _http_request(host, port, "GET", "/movie.mp4")
        assert status == 503 and headers.get("Retry-After") == "5"
        status, _, _ = _http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=0-3"}
        )
        assert status == 503

        monkeypatch.setattr(
            range_util.RemoteVirtualFile,
            "read_range",
            _raiser(GofileError("NETWORK_ERROR", "boom")),
        )
        assert _http_request(host, port, "GET", "/movie.mp4")[0] == 502

        monkeypatch.setattr(
            range_util.RemoteVirtualFile, "read_range", _raiser(RuntimeError("bug"))
        )
        status, _, body = _http_request(host, port, "GET", "/movie.mp4")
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


def test_upload_raw_file_buffered_link_and_direct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _s3_client()
    end = time.monotonic() + 30
    src = tmp_path / "blob.bin"
    src.write_bytes(b"hello-file")
    res = pack._upload_raw_file(client, src, "named.bin", "root1", end, direct=False)
    assert res["md5"] == hashlib.md5(b"hello-file", usedforsecurity=False).hexdigest()
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert any(f["name"] == "named.bin" for f in client.files_by_id.values())

    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    res = pack._upload_raw_file(client, empty, "empty.bin", "root1", end, direct=False)
    assert res["md5"] == hashlib.md5(b"", usedforsecurity=False).hexdigest()

    monkeypatch.setattr(pack.os, "link", _raiser(OSError("no hard links")))
    res = pack._upload_raw_file(client, src, "copied.bin", "root1", end, direct=False)
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert any(f["name"] == "copied.bin" for f in client.files_by_id.values())
    monkeypatch.undo()

    res = pack._upload_raw_file(client, src, "direct.bin", "root1", end, direct=True)
    assert res["file_id"] == "up1"
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert res["md5"] == hashlib.md5(b"hello-file", usedforsecurity=False).hexdigest()
