"""Shared HTTP error handling for the local gateways.

A gateway handler must never drop a connection because of a bad request: every
`do_*` method is wrapped by :func:`guard`, which turns request errors into proper
HTTP responses (400/502/503/500) and only closes the connection when a response
has already started.
"""

import functools
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Optional

from gofile_tool.errors import GofileError

CLIENT_ERROR_CODES = frozenset({"UNSAFE_PATH", "INVALID_INPUT"})
RATE_LIMIT_CODES = frozenset({"RATE_LIMIT"})
SPOOL_CHUNK_BYTES = 1 << 20


def declared_length(headers: Any) -> Optional[int]:
    """Return the declared body length, or None when missing, chunked or invalid."""
    if headers.get("Transfer-Encoding"):
        return None
    try:
        clen = int(headers.get("Content-Length", "0"))
    except ValueError:
        return None
    return clen if clen >= 0 else None


def spool_body(rfile: Any, path: Path, length: int) -> bool:
    """Stream `length` bytes from `rfile` into `path`; return False when the body ends early."""
    remaining = length
    with open(path, "wb") as fh:
        while remaining > 0:
            chunk = rfile.read(min(SPOOL_CHUNK_BYTES, remaining))
            if not chunk:
                break
            fh.write(chunk)
            remaining -= len(chunk)
    if remaining:
        path.unlink()
        return False
    return True


def status_for(exc: GofileError) -> int:
    """Map a tool error code onto the HTTP status a gateway should return."""
    if exc.code in CLIENT_ERROR_CODES:
        return 400
    if exc.code in RATE_LIMIT_CODES:
        return 503
    return 502


def guard(method: Callable[[Any], None]) -> Callable[[Any], None]:
    """Wrap a `do_*` handler so failures become HTTP responses, not dropped connections."""

    @functools.wraps(method)
    def wrapper(self: Any) -> None:
        """Run one guarded handler and turn its failure into an HTTP error response."""
        try:
            method(self)
        except GofileError as exc:
            self._fail(status_for(exc), str(exc))
        except Exception:
            self._fail(500, "Gateway request failed")

    return wrapper


class GuardedHandler(BaseHTTPRequestHandler):
    """`BaseHTTPRequestHandler` that tracks whether a response has started."""

    def send_response(self, code: int, message: Optional[str] = None) -> None:
        """Record that a response has started, then send its status line."""
        self._responded = True
        super().send_response(code, message)

    def _fail(self, status: int, message: str) -> None:
        if getattr(self, "_responded", False):
            # Headers are already on the wire; the only safe action is to close.
            self.close_connection = True
            return
        self._fail_response(status, message)

    def _fail_response(self, status: int, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(status)
        if status == 503:
            self.send_header("Retry-After", "5")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
