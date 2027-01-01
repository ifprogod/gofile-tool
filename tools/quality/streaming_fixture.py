"""Spawn-safe loopback fixture for the synthetic streaming benchmark.

The fixture serves deterministic bytes over loopback HTTP with `Range` support, so the streaming
benchmark measures this repository's code instead of a network path. It is a support module, not
a command: `benchmark_streaming.py` spawns it in a child process, and the module has to stay
importable from a spawn context (`python -m` safe, no import-time side effects, no shared socket
state assumed).

`BLOCK` is the one-mebibyte pattern every response is cut from: deterministic, so a checksum
mismatch means the transfer is wrong, never that the fixture changed.

Exit codes: none - the module has no `main`; the parent owns the lifecycle and the exit status.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from multiprocessing.connection import Connection
from multiprocessing.synchronize import Event
from urllib.parse import urlsplit

BLOCK = bytes(range(256)) * 4096  # one MiB, deterministic and bounded


def fixture_server(size: int, connection: Connection, stop: Event) -> None:
    """Serve deterministic bytes with single-body and HTTP Range responses."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if urlsplit(self.path).path != "/fixture":
                self.send_error(404)
                return

            start, end = 0, size - 1
            status = 200
            requested_range = self.headers.get("Range")
            if requested_range:
                unit, separator, bounds = requested_range.partition("=")
                left, dash, right = bounds.partition("-")
                if unit != "bytes" or not separator or not dash or not left.isdigit():
                    self.send_error(416)
                    return
                start = int(left)
                end = min(int(right), size - 1) if right.isdigit() else size - 1
                if start >= size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206

            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            try:
                position = start
                remaining = length
                while remaining:
                    offset = position % len(BLOCK)
                    chunk = BLOCK[offset : offset + min(remaining, len(BLOCK) - offset)]
                    self.wfile.write(chunk)
                    position += len(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                # A cancelled client can close the synthetic connection early.
                return

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = True
        server.timeout = 0.25
        connection.send(server.server_address[1])
        connection.close()
        while not stop.is_set():
            server.handle_request()
