"""RFC 4918 WebDAV gateway over an owned Gofile folder (`gft serve webdav`).

Supports `OPTIONS`, `PROPFIND` (Depth 0 & 1), `GET` (with HTTP `Range`), `HEAD`, `PUT`
(streaming upload), `MKCOL`, and `DELETE` with zero kernel/FUSE privileges required.
"""

import base64
import hmac
import secrets
import shutil
import tempfile
import time
from email.utils import formatdate
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, Optional, cast
from urllib.parse import unquote

from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.http_errors import (
    GuardedHandler,
    declared_length,
    guard,
    spool_body,
)
from gofile_tool.gateways.range_util import iter_remote_slices, parse_http_range
from gofile_tool.gateways.xml_mini import xml_esc
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_file

MAX_WEBDAV_PUT_BYTES = 512 * 1024 * 1024


def _resolve_dav_path(
    client: Any, root_folder_id: str, rel_parts: list[str], end: float
) -> Optional[dict[str, Any]]:
    """Walk `rel_parts` under `root_folder_id` and return Gofile item dict or `None`."""
    cur_id = normalize_code(root_folder_id)
    resp = client.info(cur_id, page=1, page_size=1000, _end=end)
    cur_data: dict[str, Any] = resp["data"]
    for idx, seg in enumerate(rel_parts):
        want = component(seg)
        children = cur_data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        found: Optional[dict[str, Any]] = None
        for ch in vals:
            if component(ch.get("name")) == want:
                found = ch
                break
        if found is None:
            return None
        if idx < len(rel_parts) - 1:
            if found.get("type") != "folder":
                return None
            cur_data = client.info(
                normalize_code(str(found["id"])), page=1, page_size=1000, _end=end
            )["data"]
        else:
            if found.get("type") == "folder":
                return dict(
                    client.info(normalize_code(str(found["id"])), page=1, page_size=1000, _end=end)[
                        "data"
                    ]
                )
            return dict(found)
    return dict(cur_data)


def _dav_response_xml(href: str, item: dict[str, Any]) -> str:
    is_dir = item.get("type") == "folder"
    name = xml_esc(item.get("name") or "/")
    mtime = formatdate(float(item.get("createTime") or 0), usegmt=True)
    if is_dir:
        res_type = "<D:collection/>"
        size_xml = ""
    else:
        res_type = ""
        size_xml = f"<D:getcontentlength>{int(item.get('size') or 0)}</D:getcontentlength>"
    return (
        "<D:response>"
        f"<D:href>{xml_esc(href)}</D:href>"
        "<D:propstat><D:prop>"
        f"<D:displayname>{name}</D:displayname>"
        f"<D:resourcetype>{res_type}</D:resourcetype>"
        f"{size_xml}"
        f"<D:getlastmodified>{xml_esc(mtime)}</D:getlastmodified>"
        "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>"
        "</D:response>"
    )


def create_webdav_gateway(
    client: Any,
    root_folder_id: str,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    auth_user: Optional[str] = None,
    auth_secret: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create an RFC 4918 WebDAV server exposing owned Gofile `root_folder_id`."""
    client.require_owner()
    norm_root = normalize_code(root_folder_id)
    spool_root = Path(tempfile.mkdtemp(prefix="gft-webdav-"))

    class WebDAVHandler(GuardedHandler):
        def log_message(self, format: str, *args: object) -> None:
            return None

        def _check_auth(self) -> bool:
            if not auth_secret:
                return True
            hdr = self.headers.get("Authorization", "")
            if hdr.startswith("Basic "):
                raw = base64.b64decode(hdr[6:].strip()).decode("utf-8", errors="replace")
                expected = f"{auth_user or 'gft'}:{auth_secret}"
                return hmac.compare_digest(raw.encode("utf-8"), expected.encode("utf-8"))
            if hdr.startswith("Bearer "):
                return hmac.compare_digest(
                    hdr[7:].strip().encode("utf-8"), auth_secret.encode("utf-8")
                )
            return False

        def _require_auth(self) -> bool:
            if self._check_auth():
                return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="gft-webdav"')
            self.end_headers()
            return False

        def _parts(self) -> list[str]:
            clean = unquote(self.path.split("?", 1)[0]).strip("/")
            return [p for p in clean.split("/") if p] if clean else []

        @guard
        def do_OPTIONS(self) -> None:
            self.send_response(200)
            self.send_header("DAV", "1")
            self.send_header("Allow", "OPTIONS, PROPFIND, GET, HEAD, PUT, MKCOL, DELETE")
            self.send_header("Content-Length", "0")
            self.end_headers()

        @guard
        def do_PROPFIND(self) -> None:
            if not self._require_auth():
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            parts = self._parts()
            target = _resolve_dav_path(client, norm_root, parts, end)
            if target is None:
                self.send_response(404)
                self.end_headers()
                return
            depth = self.headers.get("Depth", "1").strip()
            base_href = "/" + "/".join(parts)
            if target.get("type") == "folder" and not base_href.endswith("/"):
                base_href += "/"
            responses = [_dav_response_xml(base_href, target)]
            if depth != "0" and target.get("type") == "folder":
                children = target.get("children") or {}
                vals = children.values() if isinstance(children, dict) else children
                for ch in vals:
                    cname = component(ch.get("name"))
                    ch_href = f"{base_href}{cname}" + ("/" if ch.get("type") == "folder" else "")
                    responses.append(_dav_response_xml(ch_href, ch))
            xml_body = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<D:multistatus xmlns:D="DAV:">' + "".join(responses) + "</D:multistatus>"
            ).encode("utf-8")
            self.send_response(207)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml_body)))
            self.end_headers()
            self.wfile.write(xml_body)

        def _serve_get(self, send_body: bool) -> None:
            if not self._require_auth():
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            target = _resolve_dav_path(client, norm_root, self._parts(), end)
            if target is None or target.get("type") != "file":
                self.send_response(404)
                self.end_headers()
                return
            size = int(target.get("size") or 0)
            link = str(target.get("link") or "")
            rng_hdr = self.headers.get("Range")
            if rng_hdr:
                try:
                    lo, hi = cast(tuple[int, int], parse_http_range(rng_hdr, size))
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                cnt = hi - lo + 1
                # The first window is fetched before the status line so a store failure is
                # reported as 502/503; the remaining windows are relayed as they arrive.
                stream: Iterator[bytes] = (
                    iter_remote_slices(client, link, lo, cnt) if send_body else iter(())
                )
                first = next(stream, b"")
                self.send_response(206)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{size}")
                self.send_header("Content-Length", str(cnt))
                self.end_headers()
                if send_body:
                    self.wfile.write(first)
                    for chunk in stream:
                        self.wfile.write(chunk)
                return
            stream = (
                iter_remote_slices(client, link, 0, size) if send_body and size > 0 else iter(())
            )
            first = next(stream, b"")
            self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if send_body:
                self.wfile.write(first)
                for chunk in stream:
                    self.wfile.write(chunk)

        @guard
        def do_HEAD(self) -> None:
            self._serve_get(send_body=False)

        @guard
        def do_GET(self) -> None:
            self._serve_get(send_body=True)

        @guard
        def do_PUT(self) -> None:
            if not self._require_auth():
                return
            parts = self._parts()
            if not parts:
                self.send_response(405)
                self.end_headers()
                return
            clen = declared_length(self.headers)
            if clen is None:
                self.send_response(411)
                self.end_headers()
                return
            if clen > MAX_WEBDAV_PUT_BYTES:
                self.send_response(413)
                self.end_headers()
                return
            body_path = spool_root / f"{secrets.token_hex(8)}.body"
            if not spool_body(self.rfile, body_path, clen):
                self.send_response(400)
                self.end_headers()
                return
            try:
                end = time.monotonic() + float(getattr(client, "deadline", 600))
                parent = _resolve_dav_path(client, norm_root, parts[:-1], end)
                if parent is None or parent.get("type") != "folder":
                    self.send_response(409)
                    self.end_headers()
                    return
                parent_id = normalize_code(str(parent["id"]))
                leaf_name = component(parts[-1])
                existing = _resolve_dav_path(client, norm_root, parts, end)
                if existing is not None and existing.get("type") == "file":
                    client.delete([normalize_code(str(existing["id"]))])
                _upload_raw_file(
                    client, body_path, leaf_name, parent_id, end, _can_stream_directly(client)
                )
                self.send_response(201 if existing is None else 204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            finally:
                body_path.unlink()

        @guard
        def do_MKCOL(self) -> None:
            if not self._require_auth():
                return
            parts = self._parts()
            if not parts:
                self.send_response(405)
                self.end_headers()
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            if _resolve_dav_path(client, norm_root, parts, end) is not None:
                self.send_response(405)
                self.end_headers()
                return
            parent = _resolve_dav_path(client, norm_root, parts[:-1], end)
            if parent is None or parent.get("type") != "folder":
                self.send_response(409)
                self.end_headers()
                return
            client.manage("mkdir", normalize_code(str(parent["id"])), value=component(parts[-1]))
            self.send_response(201)
            self.send_header("Content-Length", "0")
            self.end_headers()

        @guard
        def do_DELETE(self) -> None:
            if not self._require_auth():
                return
            parts = self._parts()
            if not parts:
                self.send_response(403)
                self.end_headers()
                return
            end = time.monotonic() + float(getattr(client, "deadline", 300))
            target = _resolve_dav_path(client, norm_root, parts, end)
            if target is None:
                self.send_response(404)
                self.end_headers()
                return
            client.delete([normalize_code(str(target["id"]))])
            self.send_response(204)
            self.end_headers()

    class _WebDAVServer(ThreadingHTTPServer):
        def server_close(self) -> None:
            super().server_close()
            shutil.rmtree(spool_root, ignore_errors=True)

    return _WebDAVServer((host, port), WebDAVHandler)
