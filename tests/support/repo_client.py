"""In-memory Gofile client doubles for the repo, pack, sync, and download engine tests.

`InMemoryGofileRepoClient` keeps folders and blobs in memory; `DirectUnpackClient`
adds the real `DownloadMixin.download` so `pack._can_direct_unpack()` stays honest.
Nothing here touches the network."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import time
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.transfers.download import DownloadMixin
from gofile_tool.transfers.limiter import BandwidthLimiter

_DOUBLE_ID_SEQ = itertools.count(1)


class FakeResp:
    """Minimal `requests.Response` stand-in used by the in-memory Gofile double."""

    def __init__(
        self,
        status_code: int,
        body: bytes,
        headers: dict[str, str],
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self._body = body
        self.content = body
        self.headers = headers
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


class InMemoryGofileRepoClient:
    """Deterministic in-memory Gofile service double for FastCDC repo, pack, and archive tests."""

    def __init__(self) -> None:
        self.token = "tok-repo"
        self.deadline = 60.0
        self.retries = 0
        self.limiter = BandwidthLimiter(0)
        self.cancel_event = None
        self.folders: dict[str, dict[str, Any]] = {
            "root1": {"id": "root1", "name": "root", "type": "folder", "children": {}}
        }
        self._seq = 0
        self.http_blobs: dict[str, bytes] = {}
        self.http_status_override: dict[str, int] = {}
        self.files_by_id: dict[str, dict[str, Any]] = {}
        self.info_code: str | None = None
        self.get_hook: Any = None
        self.upload_error: Any = None
        self.upload_barrier: Any = None

    def require_owner(self) -> None:
        if not self.token:
            raise GofileError("AUTH_REQUIRED", "owner required")

    def new_account(self) -> None:
        self.token = "tok-fresh"

    def set_public(self, folder_id: str) -> None:
        return None

    def remaining(self, end: float) -> float:
        return max(0.1, end - time.monotonic())

    def pause(self, attempt: int, end: float, retry_after: str | None = None) -> None:
        return None

    def _next_id(self, prefix: str = "id") -> str:
        self._seq += 1
        return f"{prefix}{next(_DOUBLE_ID_SEQ)}"

    def manage(self, action: str, target: str | None = None, **kw: Any) -> dict[str, Any]:
        if action == "mkdir":
            assert target is not None
            fid = self._next_id("dir")
            nm = str(kw["value"])
            self.folders[fid] = {"id": fid, "name": nm, "type": "folder", "children": {}}
            self.folders[target]["children"][fid] = {
                "id": fid,
                "name": nm,
                "type": "folder",
            }
            return {"status": "ok", "data": {"id": fid, "code": fid}}
        if action == "account":
            return {"status": "ok", "data": {"rootFolder": "root1"}}
        raise GofileError("INVALID_INPUT", action)

    def delete(self, ids: Any) -> dict[str, Any]:
        id_set = set(ids if isinstance(ids, (list, tuple, set)) else [ids])
        for f in self.folders.values():
            for k in list(f["children"]):
                if k in id_set:
                    del f["children"][k]
        return {"ok": True}

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        if code in self.files_by_id:
            entry = self.files_by_id[code]
            return {"data": {"id": code, "type": "file", **entry}}
        if code not in self.folders:
            return {"data": {"type": "file", "id": code}}
        folder = self.folders[code]
        items = list(folder["children"].items())
        lo = (page - 1) * page_size
        hi = lo + page_size
        page_dict = dict(items[lo:hi])
        data: dict[str, Any] = {
            "id": folder["id"],
            "name": folder["name"],
            "type": "folder",
            "children": page_dict,
        }
        if self.info_code:
            data["code"] = self.info_code
        return {
            "data": data,
            "metadata": {"hasNextPage": hi < len(items)},
        }

    def walk(self, code: str, *, password: str | None = None, **kw: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        def visit(fid: str, prefix: list[str]) -> None:
            for ch in self.folders[fid]["children"].values():
                if ch["type"] == "folder":
                    visit(ch["id"], [*prefix, ch["name"]])
                else:
                    cp = dict(ch)
                    cp["_parts"] = list(prefix)
                    cp["path"] = "/".join([*prefix, ch["name"]])
                    out.append(cp)

        visit(code, [])
        return out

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
        }
        self.files_by_id[cid] = entry
        if self.upload_barrier is not None:
            self.upload_barrier.wait(timeout=15)
        if self.upload_error is not None:
            raise self.upload_error
        self.folders[parent]["children"][cid] = entry
        return {
            "ok": True,
            "file_id": cid,
            "folder_id": parent,
            "code": parent,
            "download_page": f"https://gofile.io/d/{parent}",
        }

    def download(
        self, code: str, outdir: str | os.PathLike[str], **kw: Any
    ) -> list[dict[str, Any]]:
        dest = Path(outdir)
        dest.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, Any]] = []
        for item in self.walk(code):
            p = dest / item["name"]
            blob = self.http_blobs[item["link"]]
            p.write_bytes(blob)
            results.append({"file": str(p), "ok": True, "size": len(blob), "md5_ok": True})
        return results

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
                if url in outer.http_status_override:
                    return FakeResp(outer.http_status_override[url], b"", {})
                blob = outer.http_blobs[url]
                rng = (headers or {}).get("Range")
                if rng and rng.startswith("bytes="):
                    lo_s, hi_s = rng[6:].split("-", 1)
                    lo, hi = int(lo_s), int(hi_s)
                    sl = blob[lo : hi + 1]
                    return FakeResp(
                        206,
                        sl,
                        {"Content-Range": f"bytes {lo}-{lo + len(sl) - 1}/{len(blob)}"},
                    )
                return FakeResp(200, blob, {"Content-Length": str(len(blob))})

            def post(self, url: str, data: Any = None, **kw: Any) -> FakeResp:
                if hasattr(data, "read"):
                    while data.read(65536):
                        pass
                body = json.dumps({"status": "ok", "data": {"id": "up1"}}).encode("utf-8")
                return FakeResp(200, body, {"Content-Type": "application/json"})

        return FakeSession()


class DirectUnpackClient(DownloadMixin, InMemoryGofileRepoClient):
    """Client double whose `download` is the real `DownloadMixin.download`.

    This keeps `pack._can_direct_unpack()` honest (it requires the mixin method
    identity) so the zero-temp-disk `pwrite` unpack path is exercised end to end.
    """
