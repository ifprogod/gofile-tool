"""Loopback-only HTTP and SOCKS5 proxies for genuine proxy-wire tests."""

import http.client
import select
import socket
import socketserver
import struct
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


@contextmanager
def http_proxy():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def route(self):
            u = urlsplit(self.path)
            if u.hostname != "127.0.0.1":
                self.send_error(403)
                return
            calls.append((self.command, self.path))
            c = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower()
                not in ("host", "connection", "proxy-connection", "proxy-authorization")
            }
            try:
                c.request(
                    self.command,
                    u.path + ("?" + u.query if u.query else ""),
                    body=body,
                    headers=headers,
                )
                r = c.getresponse()
                data = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("connection", "transfer-encoding", "server", "date"):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
            finally:
                c.close()

        do_GET = do_POST = do_PUT = do_DELETE = route

    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{s.server_port}", calls
    finally:
        s.shutdown()
        s.server_close()
        t.join()


def read_exact(s, n):
    out = b""
    while len(out) < n:
        chunk = s.recv(n - len(out))
        if not chunk:
            raise ConnectionError("unexpected EOF")
        out += chunk
    return out


@contextmanager
def socks_proxy():
    calls = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            client = self.request
            client.settimeout(10)
            try:
                version, count = read_exact(client, 2)
                read_exact(client, count)
                client.sendall(b"\x05\x00")
                version, cmd, _, kind = read_exact(client, 4)
                if kind == 1:
                    host = socket.inet_ntoa(read_exact(client, 4))
                elif kind == 3:
                    host = read_exact(client, read_exact(client, 1)[0]).decode()
                else:
                    return
                port = struct.unpack("!H", read_exact(client, 2))[0]
                if host != "127.0.0.1" or cmd != 1:
                    return
                calls.append((host, port, kind))
                with socket.create_connection((host, port), timeout=5) as remote:
                    client.sendall(
                        b"\x05\x00\x00\x01" + socket.inet_aton("127.0.0.1") + b"\x00\x00"
                    )
                    while True:
                        ready, _, _ = select.select([client, remote], [], [], 5)
                        if not ready:
                            return
                        for source in ready:
                            data = source.recv(65536)
                            if not data:
                                return
                            (remote if source is client else client).sendall(data)
            except (OSError, ConnectionError):
                pass

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    s = Server(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    try:
        yield f"socks5h://127.0.0.1:{s.server_address[1]}", calls
    finally:
        s.shutdown()
        s.server_close()
        t.join()
