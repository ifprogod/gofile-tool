"""Local-first web UI, bound to loopback by default with a per-process token.

The static shell is public and contains no data; every API response requires the token in the
`X-GFT-Token` header, never in the URL. Non-loopback binding is refused unless an explicit strong
token and a TLS-terminating reverse proxy are supplied, and wildcard binds are always refused.
"""

from __future__ import annotations

import ipaddress
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import urlparse

from gofile_tool.errors import GofileError
from gofile_tool.observability import Metrics, health_snapshot

MIN_TOKEN_LENGTH = 32
MIN_TOKEN_DISTINCT = 12
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
# Non-parsable bind-all spellings; literal IP wildcard addresses are detected with `ipaddress`.
WILDCARD_HOSTS = ("", "*", "[::]")


def _is_unspecified_address(host: Any) -> bool:
    """Return True for the unspecified (bind-all) IPv4/IPv6 addresses."""
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

_INDEX = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gofile-tool</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<link rel="stylesheet" href="static/app.css"></head>
<body><h1>gofile-tool local console</h1>
<p>Read-only status. Mutations remain CLI/MCP operations with explicit approval.</p>
<button id="refresh" type="button">Refresh health</button><pre id="out">loading…</pre>
<script src="static/app.js" defer></script></body></html>"""

_APP_CSS = """body{font:16px system-ui;margin:2rem;max-width:60rem}
code{background:#eee;padding:.2rem}
button{padding:.5rem 1rem}
pre{background:#111;color:#0f0;padding:1rem;overflow:auto}"""

# The token travels in the URL fragment (never sent to the server, logs or
# Referer) and is replayed only as a request header.
_APP_JS = """'use strict';
(function () {
  var out = document.getElementById('out');
  var token = new URLSearchParams(window.location.hash.replace(/^#/, '')).get('token') || '';
  function load() {
    fetch('api/health', {headers: {'X-GFT-Token': token}})
      .then(function (r) { return r.json(); })
      .then(function (j) { out.textContent = JSON.stringify(j, null, 2); })
      .catch(function (e) { out.textContent = 'Request failed: ' + e.message; });
  }
  document.getElementById('refresh').addEventListener('click', load);
  load();
})();"""


def validate_token(token: object) -> str:
    """Require a token long and varied enough to resist guessing."""
    if (
        not isinstance(token, str)
        or len(token) < MIN_TOKEN_LENGTH
        or len(set(token)) < MIN_TOKEN_DISTINCT
    ):
        raise GofileError(
            "INVALID_INPUT",
            f"Web UI token must be at least {MIN_TOKEN_LENGTH} characters with at least "
            f"{MIN_TOKEN_DISTINCT} distinct characters; generate one with "
            '`python -c "import secrets; print(secrets.token_urlsafe(32))"`',
        )
    return token


class WebUIState:
    """Metrics, access token, and start time shown by the web console."""

    def __init__(
        self,
        metrics: Metrics,
        *,
        token: Optional[str] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        self.metrics = metrics
        self.token_explicit = token is not None
        self.token = validate_token(token) if token is not None else secrets.token_urlsafe(32)
        self.extra = extra or {}
        self.started_at = time.time()


class WebUIServer:
    """Loopback-first HTTP server for the local web console."""

    def __init__(
        self,
        state: WebUIState,
        *,
        host: str = "127.0.0.1",
        port: int = 8787,
        allow_remote: bool = False,
    ) -> None:
        if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
            # Port 0 asks the OS for an ephemeral port; anything else must be a real port.
            raise GofileError("INVALID_INPUT", "Web UI port must be between 0 and 65535")
        if host in WILDCARD_HOSTS or _is_unspecified_address(host):
            raise GofileError(
                "INVALID_INPUT",
                "Refusing wildcard Web UI binding; bind one specific interface "
                "(loopback, or the address of your TLS reverse proxy)",
            )
        if host not in LOOPBACK_HOSTS:
            if not allow_remote:
                raise GofileError(
                    "INVALID_INPUT",
                    "Refusing non-loopback Web UI binding without allow_remote=True; "
                    "use a TLS reverse proxy and a strong explicit token",
                )
            if not state.token_explicit:
                raise GofileError(
                    "INVALID_INPUT",
                    "Non-loopback Web UI binding requires an explicit strong token "
                    "(set GFT_WEB_TOKEN)",
                )
        self.state = state
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            """Serve the console assets and the token-protected health endpoint."""

            server_version = "gofile-tool-webui/1"

            def log_message(self, format: str, *args: Any) -> None:
                """Discard the default request log."""
                return

            def _token_matches(self, supplied: str) -> bool:
                # Byte comparison also accepts non-ASCII header input without raising.
                return secrets.compare_digest(supplied.encode("utf-8"), state.token.encode("utf-8"))

            def _authorized(self) -> bool:
                # Header only: a token in the query string would leak through access
                # logs, browser history and Referer headers.
                return self._token_matches(self.headers.get("X-GFT-Token", ""))

            def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", _CSP)
                self.end_headers()
                self.wfile.write(body)

            def _json(self, payload: Any, status: int = 200) -> None:
                raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
                self._send(raw, "application/json; charset=utf-8", status)

            def do_GET(self) -> None:
                """Serve the console page, its static assets, or the health endpoint."""
                path = urlparse(self.path).path
                if path == "/":
                    self._send(_INDEX.encode("utf-8"), "text/html; charset=utf-8")
                    return
                if path == "/static/app.js":
                    self._send(_APP_JS.encode("utf-8"), "text/javascript; charset=utf-8")
                    return
                if path == "/static/app.css":
                    self._send(_APP_CSS.encode("utf-8"), "text/css; charset=utf-8")
                    return
                if path == "/api/health":
                    if not self._authorized():
                        self._json({"ok": False, "error": "AUTH_REQUIRED"}, 401)
                        return
                    payload = health_snapshot(state.metrics, extra=state.extra)
                    payload["uptime_seconds"] = time.time() - state.started_at
                    self._json(payload)
                    return
                self._json({"ok": False, "error": "NOT_FOUND"}, 404)

        return Handler

    def start(self, *, background: bool = True) -> "WebUIServer":
        """Bind the server and, by default, serve it on a background thread."""
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._handler())
        self.port = int(self._httpd.server_address[1])
        if background:
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
        return self

    def serve_forever(self) -> None:
        """Serve requests in the calling thread until the server is stopped."""
        if self._httpd is None:
            self.start(background=False)
        if self._httpd is None:  # defensive: start() either binds or raises
            raise GofileError("FILESYSTEM_ERROR", "Web UI server failed to start")
        self._httpd.serve_forever()

    def stop(self) -> None:
        """Stop the server and join its background thread."""
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def url(self) -> str:
        """Return the console URL; the token stays in the fragment."""
        # The fragment keeps the token out of every request the server or a proxy sees.
        return f"http://{self.host}:{self.port}/#token={self.state.token}"


def create_app(metrics: Optional[Metrics] = None, **kwargs: Any) -> WebUIServer:
    """Application factory used by the CLI and tests."""
    return WebUIServer(WebUIState(metrics or Metrics(), **kwargs))
