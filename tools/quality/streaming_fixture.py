"""Spawn-safe loopback fixture for the synthetic streaming benchmark."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from multiprocessing.connection import Connection
from multiprocessing.synchronize import Event

BLOCK = bytes(range(256)) * 4096  # one MiB, deterministic and bounded


def fixture_server(size: int, connection: Connection, stop: Event) -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path != "/fixture":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            try:
                full, extra = divmod(size, len(BLOCK))
                for _ in range(full):
                    self.wfile.write(BLOCK)
                if extra:
                    self.wfile.write(BLOCK[:extra])
            except (BrokenPipeError, ConnectionResetError):
                # A cancelled client can close the synthetic connection early.
                return

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.25
        connection.send(server.server_address[1])
        connection.close()
        while not stop.is_set():
            server.handle_request()
