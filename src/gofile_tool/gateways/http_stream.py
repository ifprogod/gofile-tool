"""Local HTTP 206 Partial Content streaming server over Gofile shares, `.gftpack`, and `.gftenc`.

Serves range requests for video seeking, DuckDB/Parquet queries, and browser downloads straight from
chunked or encrypted remote artifacts, without local staging.
"""

import hmac
import json
import mimetypes
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from typing import Any, Optional, cast
from urllib.parse import unquote

from gofile_tool.gateways.http_errors import GuardedHandler, guard
from gofile_tool.gateways.http_ranges import (
    RemoteVirtualFile,
    build_virtual_catalog,
    parse_http_range,
)


def create_http_gateway(
    client: Any,
    code: str,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    password: Optional[str] = None,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
    auth_secret: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a `ThreadingHTTPServer` serving `code` with full `HTTP 206 Range` support."""
    catalog: dict[str, RemoteVirtualFile] = build_virtual_catalog(
        client,
        code,
        password=password,
        passphrase=passphrase,
        private_key=private_key,
    )

    class StreamHandler(GuardedHandler):
        """Serve the catalog listing and byte ranges over HTTP."""

        def log_message(self, format: str, *args: object) -> None:
            """Discard the default request log."""
            return None

        def _authorized(self) -> bool:
            if not auth_secret:
                return True
            hdr = self.headers.get("Authorization", "")
            expected = f"Bearer {auth_secret}"
            return hmac.compare_digest(hdr.encode("utf-8"), expected.encode("utf-8"))

        def _handle_request(self, send_body: bool) -> None:
            if not self._authorized():
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Bearer realm="gft-http"')
                self.end_headers()
                return

            clean_path = unquote(self.path.split("?", 1)[0]).strip("/")
            if not clean_path:
                listing = [
                    {"name": k, "size": v.size, "mode": v.mode} for k, v in sorted(catalog.items())
                ]
                body = json.dumps({"files": listing}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
                return

            vfile = catalog.get(clean_path)
            if vfile is None:
                self.send_response(404)
                self.end_headers()
                return

            ctype = mimetypes.guess_type(vfile.name)[0] or "application/octet-stream"
            rng_hdr = self.headers.get("Range")
            if rng_hdr:
                try:
                    lo, hi = cast(tuple[int, int], parse_http_range(rng_hdr, vfile.size))
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{vfile.size}")
                    self.end_headers()
                    return
                length = hi - lo + 1
                # Fetch the first window before the status line so a store failure becomes a
                # 502/503, then relay the remaining windows with bounded memory.
                stream: Iterator[bytes] = vfile.iter_range(lo, length) if send_body else iter(())
                first = next(stream, b"")
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{vfile.size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                if send_body:
                    self.wfile.write(first)
                    for chunk in stream:
                        self.wfile.write(chunk)
                return

            stream = vfile.iter_range(0, vfile.size) if send_body else iter(())
            first = next(stream, b"")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(vfile.size))
            self.end_headers()
            if send_body:
                self.wfile.write(first)
                for chunk in stream:
                    self.wfile.write(chunk)

        @guard
        def do_HEAD(self) -> None:
            """Answer with headers only."""
            self._handle_request(send_body=False)

        @guard
        def do_GET(self) -> None:
            """Answer with the listing or the requested byte range."""
            self._handle_request(send_body=True)

    return ThreadingHTTPServer((host, port), StreamHandler)
