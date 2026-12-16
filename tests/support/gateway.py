"""In-memory Gofile double and raw HTTP helpers shared by the gateway, Git LFS, watcher, and
lifecycle tests.

`GatewayClient` implements only the client surface those modules call; nothing here touches
the network beyond loopback.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import socket
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from gofile_tool.errors import GofileError
from gofile_tool.transfers.limiter import BandwidthLimiter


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


def http_request(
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


def dav_client() -> GatewayClient:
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
    client._seq = 1
    return client


def s3_client() -> GatewayClient:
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
    client._seq = 1
    return client


def raw_request(host: str, port: int, request: bytes, *, half_close: bool = False) -> bytes:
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


def status_line(response: bytes) -> bytes:
    return response.split(b"\r\n", 1)[0]


def raiser(exc: BaseException) -> Any:
    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc

    return _raise


def sigv4_headers(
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
