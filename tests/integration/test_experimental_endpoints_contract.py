"""Response-shape contract for the experimental recycle/restore endpoints (analysis item 3).

Request shapes are pinned by `test_management_wire.py` (explicit fixtures, not derived from
`OPERATIONS`). This file pins the other half: how upstream-shaped responses map to the stable
`GofileError` envelope the CLI publishes, and that server-controlled text never leaks into a
message. Upstream drift in either direction must fail here before it fails a user.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.api import transport

# (action, http_status, upstream_body, expected_code, expected_retryable, expected_api_status,
#  expected_message) — None code means a success payload the caller receives verbatim.
_NOT_FOUND_HINT = (
    "; the service has nothing at that ID. The same answer covers a mistyped or deleted "
    "ID and a folder the expiry policy already emptied — open https://gofile.io/d/CONTENT_ID "
    "to check it by hand, and `gft tree --json` to see what the current token can still reach"
)

CASES = [
    (
        "restore",
        200,
        {"status": "ok", "data": {"result": True}},
        None,
        None,
        None,
        None,
    ),
    (
        "restore",
        404,
        {"status": "error-notFound", "error": {"message": "SECRET-UPSTREAM"}},
        "NOT_FOUND",
        False,
        "error-notFound",
        f"Gofile request failed (HTTP 404, status error-notFound){_NOT_FOUND_HINT}",
    ),
    (
        "restore",
        429,
        {"status": "error-rateLimit"},
        "RATE_LIMIT",
        True,
        "error-rateLimit",
        "Gofile request failed (HTTP 429, status error-rateLimit)",
    ),
    (
        "restore",
        500,
        {"status": "error", "detail": "boom"},
        "NETWORK_ERROR",
        True,
        None,
        "Gofile request failed (HTTP 500, unrecognized status)",
    ),
    (
        "restore",
        200,
        {"status": "success", "data": {"result": True}},
        "API_ERROR",
        False,
        None,
        "Gofile request failed (HTTP 200, unrecognized status)",
    ),
    (
        "empty-recycle",
        200,
        {"status": "ok", "data": {}},
        None,
        None,
        None,
        None,
    ),
    (
        "empty-recycle",
        404,
        {"status": "error-notFound"},
        "NOT_FOUND",
        False,
        "error-notFound",
        f"Gofile request failed (HTTP 404, status error-notFound){_NOT_FOUND_HINT}",
    ),
    (
        "empty-recycle",
        403,
        {"status": "error-notOwner"},
        "ACCESS_DENIED",
        False,
        "error-notOwner",
        "Gofile request failed (HTTP 403, status error-notOwner)",
    ),
    (
        "empty-recycle",
        429,
        {"status": "error-rateLimit"},
        "RATE_LIMIT",
        True,
        "error-rateLimit",
        "Gofile request failed (HTTP 429, status error-rateLimit)",
    ),
]


@pytest.mark.parametrize(
    "action,http_status,body,expected_code,expected_retryable,expected_api_status,expected_message",
    CASES,
    ids=[f"{case[0]}-{case[1]}" for case in CASES],
)
def test_experimental_endpoint_response_contract(
    monkeypatch,
    action,
    http_status,
    body,
    expected_code,
    expected_retryable,
    expected_api_status,
    expected_message,
):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def dispatch(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            payload = json.dumps(body).encode()
            self.send_response(http_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PUT = do_DELETE = dispatch

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(transport, "API", f"http://127.0.0.1:{server.server_port}")
    client = Gofile(token="test-owner", retries=0)
    try:
        if expected_code is None:
            # Success returns the decoded envelope body, redacted, verbatim.
            assert client.manage(action, "source") == body
            return
        with pytest.raises(GofileError) as raised:
            client.manage(action, "source")
        error = raised.value
        assert (
            error.code,
            error.retryable,
            error.api_status,
            error.http_status,
        ) == (expected_code, expected_retryable, expected_api_status, http_status)
        assert str(error) == expected_message
        # Server-controlled text is never echoed, even when it resembles an error code.
        assert "SECRET-UPSTREAM" not in str(error)
        envelope = error.as_dict()
        assert set(envelope) == {
            "code",
            "message",
            "retryable",
            "http_status",
            "api_status",
            "suggestion",
        }
        assert envelope["code"] == expected_code
        assert envelope["retryable"] is expected_retryable
    finally:
        server.shutdown()
        server.server_close()
