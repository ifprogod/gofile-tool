"""Segmented HTTP Range download over a loopback server."""

import hashlib
import http.server
import os
import re
import socketserver
import threading
from pathlib import Path

import pytest

from gofile_tool import Gofile


def test_segmented_range_download_over_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)  # > 6 MiB to trigger multi-segment Range
    md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    range_hits: list[tuple[int, int]] = []
    hit_lock = threading.Lock()

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            rng = self.headers.get("Range", "")
            m = re.fullmatch(r"bytes=(\d+)-(\d+)", rng)
            if m:
                start, end = int(m.group(1)), int(m.group(2))
                end = min(end, len(payload) - 1)
                chunk = payload[start : end + 1]
                with hit_lock:
                    range_hits.append((start, end))
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

    class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True

    with ThreadedTCPServer(("127.0.0.1", 0), RangeHandler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/big.bin"
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.http.trusted_download_url",
                lambda u: u,
            )
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.transfer.trusted_download_url",
                lambda u: u,
            )
            client = Gofile(token="guest-tok", auth_mode="api")
            client.walk = lambda code, **kw: [  # type: ignore[method-assign]
                {
                    "id": "file-1",
                    "name": "big.bin",
                    "size": len(payload),
                    "md5": md5,
                    "link": url,
                }
            ]
            out = tmp_path / "seg_out"
            results = client.download("code1", out, workers=2, segments=3)
            assert len(results) == 1 and results[0]["ok"] is True
            assert results[0].get("segments") == 3
            assert (out / "big.bin").read_bytes() == payload
            assert len(range_hits) == 3
        finally:
            srv.shutdown()
