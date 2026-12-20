"""Offline protocol matrix against the gateway's real loopback HTTP server."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.gateways import http_stream, s3, webdav
from tests.support.gateway import GatewayClient, http_request


@pytest.fixture(params=["http", "webdav", "s3"])
def gateway(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[tuple[str, int, str, str]]:
    """Start a gateway over an in-memory store; no external service is contacted."""
    client = GatewayClient()
    for name, data in (("file.bin", b"0123456789"), ("empty.bin", b"")):
        path = tmp_path / name
        path.write_bytes(data)
        client.upload(path, folder_id="root1")
    kind = str(request.param)
    server: Any
    if kind == "http":
        server = http_stream.create_http_gateway(client, "root1", port=0)
    elif kind == "webdav":
        server = webdav.create_webdav_gateway(client, "root1", port=0)
    else:
        server = s3.create_s3_gateway(client, "root1", bucket_name="bucket", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield (
            str(server.server_address[0]),
            int(server.server_address[1]),
            kind,
            ("/bucket" if kind == "s3" else ""),
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_get_head_and_byte_range_matrix(gateway: tuple[str, int, str, str]) -> None:
    host, port, kind, prefix = gateway
    path = f"{prefix}/file.bin"
    status, headers, body = http_request(host, port, "GET", path)
    assert (status, body) == (200, b"0123456789")
    assert headers["Content-Length"] == "10"
    assert headers["Accept-Ranges"] == "bytes"
    status, headers, body = http_request(host, port, "HEAD", path)
    assert (status, body) == (200, b"")
    assert headers["Content-Length"] == "10"

    for header, expected, content_range in (
        ("bytes=2-5", b"2345", "bytes 2-5/10"),
        ("bytes=7-", b"789", "bytes 7-9/10"),
        ("bytes=-3", b"789", "bytes 7-9/10"),
        ("bytes=8-99", b"89", "bytes 8-9/10"),
    ):
        status, headers, body = http_request(host, port, "GET", path, headers={"Range": header})
        assert (status, body) == (206, expected)
        assert headers["Content-Range"] == content_range
        assert headers["Content-Length"] == str(len(expected))
        if kind == "s3":
            assert headers["ETag"]

    status, headers, _ = http_request(host, port, "GET", path, headers={"Range": "bytes=10-"})
    assert status == 416
    if kind != "s3":
        assert headers["Content-Range"] == "bytes */10"


def test_empty_object_get_head_and_range(gateway: tuple[str, int, str, str]) -> None:
    host, port, _, prefix = gateway
    path = f"{prefix}/empty.bin"
    for method in ("GET", "HEAD"):
        status, headers, body = http_request(host, port, method, path)
        assert (status, body) == (200, b"")
        assert headers["Content-Length"] == "0"
    status, _, _ = http_request(host, port, "GET", path, headers={"Range": "bytes=0-0"})
    assert status == 416


def test_curl_range_smoke(gateway: tuple[str, int, str, str]) -> None:
    if os.environ.get("GFT_INTEROP_SMOKE") != "1":
        pytest.skip("set GFT_INTEROP_SMOKE=1 to run local curl interoperability smoke")
    curl = shutil.which("curl")
    if curl is None:
        pytest.skip("curl is not installed")
    host, port, _, prefix = gateway
    result = subprocess.run(
        [
            curl,
            "--silent",
            "--show-error",
            "--fail",
            "--range",
            "3-6",
            f"http://{host}:{port}{prefix}/file.bin",
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    assert result.stdout == b"3456"
