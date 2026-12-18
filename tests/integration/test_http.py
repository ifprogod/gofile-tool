"""Real requests streaming against an in-process local HTTP fixture (not Gofile)."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gofile_tool import core
from gofile_tool.transfers import download_worker as transfers


@pytest.fixture
def server():
    data = b"actual-network-fixture-" * 8192
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers.get("Range")))
            start = int(self.headers.get("Range", "bytes=0-").split("=")[1].split("-")[0])
            partial = "Range" in self.headers and self.path == "/range"
            body = data[start:] if partial else data
            self.send_response(206 if partial else 200)
            self.send_header("Content-Length", str(len(body)))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            self.end_headers()
            self.wfile.write(body)

    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=s.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{s.server_port}", data, calls
    s.shutdown()
    s.server_close()
    thread.join()


@pytest.mark.parametrize("endpoint", ["/range", "/ignored-range"])
def test_real_http_resume(server, endpoint, tmp_path, monkeypatch):
    url, data, calls = server
    # A loopback URL is allowed only within this test fixture.
    monkeypatch.setattr(transfers.http, "trusted_download_url", lambda u: u)
    monkeypatch.setattr(transfers.transfer, "trusted_download_url", lambda u: u)
    f = {
        "id": "fixture",
        "name": "file.bin",
        "size": len(data),
        "md5": hashlib.md5(data).hexdigest(),
        "link": url + endpoint,
    }
    (tmp_path / "file.bin.part").write_bytes(data[:123])
    (tmp_path / "file.bin.part.json").write_text(
        json.dumps({k: f[k] for k in ("id", "size", "md5")})
    )
    g = core.Gofile(token="test", retries=0)
    result = g._get_one(f, tmp_path)
    assert result["ok"]
    assert (tmp_path / "file.bin").read_bytes() == data
    assert calls == [(endpoint, "bytes=123-")]
