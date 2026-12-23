"""Owner-operation HTTP bodies verified independently of the client route table."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from gofile_tool import Gofile
from gofile_tool.api import transport

# Expected wire contracts are explicit fixtures, not derived from OPERATIONS.
CASES = [
    ("register", "POST", "/accounts", {"email": "new@example.com"}),
    (
        "mkdir",
        "POST",
        "/contents/createFolder",
        {"parentFolderId": "source", "folderName": "new", "public": False},
    ),
    (
        "rename",
        "PUT",
        "/contents/source/update",
        {"attribute": "name", "attributeValue": "new", "recursive": False},
    ),
    (
        "set",
        "PUT",
        "/contents/source/update",
        {"attribute": "description", "attributeValue": "new", "recursive": False},
    ),
    ("copy", "POST", "/contents/copy", {"contentsId": "source", "folderId": "dest"}),
    ("move", "PUT", "/contents/move", {"contentsId": "source", "folderId": "dest"}),
    ("import", "POST", "/contents/import", {"contentsId": "source"}),
    ("restore", "POST", "/contents/restore", {"contentsId": "source"}),
    ("search", "GET", "/contents/search", {"contentId": "source", "searchedString": "query"}),
    ("direct-link", "POST", "/contents/source/directlinks", {"expireTime": 123}),
    ("update-link", "PUT", "/contents/source/directlinks/link", {"expireTime": 123}),
    ("delete-link", "DELETE", "/contents/source/directlinks/link", {}),
    ("empty-recycle", "DELETE", "/contents/recycle", {}),
    ("account", "GET", "/accounts/8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e", {}),
    (
        "reset-token",
        "POST",
        "/accounts/8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e/resettoken",
        {},
    ),
    ("servers", "GET", "/servers", {}),
]


def test_management_over_real_loopback_http(monkeypatch):
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def dispatch(self):
            parsed = urlsplit(self.path)
            if self.command == "GET":
                payload = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            else:
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            observed.append((self.command, parsed.path, payload, self.headers.get("Authorization")))
            if parsed.path == "/accounts/getid":
                body = b'{"status":"ok","data":{"id":"8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"}}'
            elif self.command == "DELETE" and parsed.path == "/contents":
                body = b'{"status":"ok","data":{}}'
            else:
                body = b'{"status":"ok","data":{"token":"redact-me","result":true}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PUT = do_DELETE = dispatch

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(transport, "API", f"http://127.0.0.1:{server.server_port}")
    client = Gofile(token="test-owner", retries=0)
    try:
        for action, method, path, expected in CASES:
            value = (
                {"expireTime": 123}
                if action in ("direct-link", "update-link")
                else "new@example.com"
                if action == "register"
                else "new"
            )
            response = client.manage(
                action,
                "source",
                destination="dest",
                value=value,
                attribute="description",
                link_id="link",
                query="query",
            )
            assert "redact-me" not in json.dumps(response)
            if action in {"account", "reset-token"}:
                assert observed[-2] == ("GET", "/accounts/getid", {}, "Bearer test-owner")
            assert observed[-1][:3] == (method, path, expected)
            assert observed[-1][3] == (
                None if action in {"servers", "register"} else "Bearer test-owner"
            )
        client.set_attribute("source", "expiry", 1_800_000_000, delete_after_expiry=True)
        assert observed[-1] == (
            "PUT",
            "/contents/source/update",
            {
                "attribute": "expiry",
                "attributeValue": 1_800_000_000,
                "recursive": False,
                "deleteAfterExpiry": True,
            },
            "Bearer test-owner",
        )
        delete_result = client.delete("source")
        assert delete_result == {"status": "ok", "data": {}}
        assert observed[-1] == (
            "DELETE",
            "/contents",
            {"contentsId": "source"},
            "Bearer test-owner",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
