"""HTTP gateway responses: listing, ranges, authentication, and upstream failure mapping."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import http_ranges, http_stream
from tests.support.gateway import GatewayClient, http_request, raiser


def test_http_gateway_serves_listing_ranges_and_auth(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "movie.mp4"
    payload = b"0123456789" * 5
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, body = http_request(host, port, "GET", "/")
        assert status == 200
        assert json.loads(body.decode("utf-8"))["files"][0]["name"] == "movie.mp4"

        status, headers, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == payload
        assert headers["Accept-Ranges"] == "bytes"

        status, headers, body = http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=5-9"}
        )
        assert status == 206 and body == payload[5:10]
        assert headers["Content-Range"] == f"bytes 5-9/{len(payload)}"

        status, _, _ = http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=999-1999"}
        )
        assert status == 416

        status, _, _ = http_request(host, port, "GET", "/missing.mp4")
        assert status == 404

        status, _, body = http_request(host, port, "HEAD", "/movie.mp4")
        assert status == 200 and body == b""
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_bearer_auth(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "f.bin"
    src.write_bytes(b"data")
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0, auth_secret="s3cret")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = http_request(host, port, "GET", "/f.bin")
        assert status == 401
        assert headers["WWW-Authenticate"] == 'Bearer realm="gft-http"'

        status, _, body = http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer s3cret"}
        )
        assert status == 200 and body == b"data"

        status, _, _ = http_request(
            host, port, "GET", "/f.bin", headers={"Authorization": "Bearer wrong"}
        )
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_head_listing_and_head_range(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "f.bin"
    src.write_bytes(b"0123456789")
    client.upload(src, folder_id="root1")

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "HEAD", "/")
        assert status == 200 and body == b""

        status, headers, body = http_request(
            host, port, "HEAD", "/f.bin", headers={"Range": "bytes=2-5"}
        )
        assert status == 206 and body == b""
        assert headers["Content-Range"] == "bytes 2-5/10"
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_upstream_failures_become_status_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = GatewayClient()
    src = tmp_path / "movie.mp4"
    src.write_bytes(b"0123456789")
    client.upload(src, folder_id="root1")
    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == b"0123456789"

        monkeypatch.setattr(
            http_ranges.RemoteVirtualFile,
            "read_range",
            raiser(GofileError("RATE_LIMIT", "slow")),
        )
        status, headers, _ = http_request(host, port, "GET", "/movie.mp4")
        assert status == 503 and headers.get("Retry-After") == "5"
        status, _, _ = http_request(host, port, "GET", "/movie.mp4", headers={"Range": "bytes=0-3"})
        assert status == 503

        monkeypatch.setattr(
            http_ranges.RemoteVirtualFile,
            "read_range",
            raiser(GofileError("NETWORK_ERROR", "boom")),
        )
        assert http_request(host, port, "GET", "/movie.mp4")[0] == 502

        monkeypatch.setattr(
            http_ranges.RemoteVirtualFile, "read_range", raiser(RuntimeError("bug"))
        )
        status, _, body = http_request(host, port, "GET", "/movie.mp4")
        assert status == 500 and b"Gateway request failed" in body

        handler_cls = server.RequestHandlerClass
        stub = handler_cls.__new__(handler_cls)
        stub._responded = True
        stub.close_connection = False
        handler_cls.do_GET(stub)
        assert stub.close_connection is True
    finally:
        server.shutdown()
        server.server_close()
