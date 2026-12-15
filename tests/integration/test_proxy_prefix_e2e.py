"""End-to-end proxy-prefix routing with local TLS and a loopback-only upstream."""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from gofile_tool import AsyncGofile


def _write_loopback_certificate(tmp_path: Path) -> tuple[Path, Path]:
    """Create a short-lived loopback CA/server certificate without external tools or network."""
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "gft-loopback-proxy-test")])
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=2))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "loopback-proxy-ca.pem"
    key_path = tmp_path / "loopback-proxy-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _QuietHandler(BaseHTTPRequestHandler):
    """Keep test-server output out of pytest logs."""

    def log_message(self, _format: str, *_args: Any) -> None:
        return None


def test_async_client_routes_through_tls_reverse_proxy_and_preserves_tls_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cert_path, key_path = _write_loopback_certificate(tmp_path)
    upstream_requests: list[tuple[str, str | None]] = []
    proxy_requests: list[tuple[str, str | None]] = []
    observations_lock = threading.Lock()

    class UpstreamHandler(_QuietHandler):
        def do_GET(self) -> None:
            with observations_lock:
                upstream_requests.append((self.path, self.headers.get("Authorization")))
            body = json.dumps(
                {
                    "status": "ok",
                    "data": {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                    },
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), UpstreamHandler)
    upstream.daemon_threads = True

    class ReverseProxyHandler(_QuietHandler):
        def do_GET(self) -> None:
            authorization = self.headers.get("Authorization")
            with observations_lock:
                proxy_requests.append((self.path, authorization))
            prefix = "/gofile/"
            if not self.path.startswith(prefix):
                self.send_error(404)
                return
            destination = urlsplit(self.path[len(prefix) :])
            # The local reverse proxy only accepts the API host and forwards to loopback. It
            # cannot accidentally relay this test request to a public service.
            if destination.scheme != "https" or destination.netloc != "api.gofile.io":
                self.send_error(403)
                return
            connection = http.client.HTTPConnection(
                "127.0.0.1", upstream.server_port, timeout=5
            )
            try:
                headers = {"Authorization": authorization} if authorization else {}
                connection.request("GET", destination.path or "/", headers=headers)
                response = connection.getresponse()
                body = response.read()
                self.send_response(response.status)
                self.send_header(
                    "Content-Type", response.getheader("Content-Type", "application/json")
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            finally:
                connection.close()

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), ReverseProxyHandler)
    proxy.daemon_threads = True
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)

    upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    proxy_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    upstream_thread.start()
    proxy_thread.start()

    # Guard against a regression that sends this test to Gofile directly. Both the configured
    # proxy and its fake upstream are loopback-only; no public hostname may be connected.
    real_connect = socket.socket.connect

    def loopback_only_connect(sock: socket.socket, address: Any) -> Any:
        if not isinstance(address, tuple) or not ipaddress.ip_address(address[0]).is_loopback:
            raise AssertionError(f"test attempted a non-loopback connection: {address!r}")
        return real_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only_connect)
    prefix = f"https://127.0.0.1:{proxy.server_port}/gofile"

    async def scenario() -> dict[str, Any]:
        async with AsyncGofile(
            token="fixture-proxy-token",
            auth_mode="api",
            http2=True,
            proxy_prefix=prefix,
            ca_bundle=cert_path,
            retries=0,
        ) as client:
            # Custom routing/trust policy must use the sync transport rather than an HTTPX client
            # that would silently bypass the configured Requests policy.
            assert client.http2_enabled is False
            assert client._httpx_client is None
            return await client.request("GET", "/contents/e2e")

    try:
        result = asyncio.run(scenario())
        assert result["status"] == "ok"
        assert result["data"] == {
            "path": "/contents/e2e",
            "authorization": "Bearer fixture-proxy-token",
        }
        assert proxy_requests == [
            ("/gofile/https://api.gofile.io/contents/e2e", "Bearer fixture-proxy-token")
        ]
        assert upstream_requests == [
            ("/contents/e2e", "Bearer fixture-proxy-token")
        ]
    finally:
        proxy.shutdown()
        upstream.shutdown()
        proxy.server_close()
        upstream.server_close()
        proxy_thread.join(timeout=5)
        upstream_thread.join(timeout=5)
