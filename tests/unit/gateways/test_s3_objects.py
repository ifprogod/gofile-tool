"""S3 gateway object listing, HEAD, and key lookup."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from gofile_tool.gateways import s3
from tests.support.gateway import (
    http_request,
    s3_client,
)


def test_s3_gateway_listing_and_object_access(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "GET", "/")
        assert status == 200 and b"<Name>mybucket</Name>" in body

        status, _, body = http_request(host, port, "GET", "/mybucket")
        assert status == 200 and b"<Key>obj.txt</Key>" in body

        status, _, body = http_request(host, port, "GET", "/mybucket?prefix=zzz")
        assert status == 200 and b"<KeyCount>0</KeyCount>" in body

        status, _, body = http_request(host, port, "GET", "/other")
        assert status == 404 and b"NoSuchBucket" in body

        status, _, body = http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 200 and body == b"s3 payload"

        status, headers, body = http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=0-2"}
        )
        assert status == 206 and body == b"s3 "[:3]
        assert headers["Content-Range"] == "bytes 0-2/10"

        status, _, body = http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=900-999"}
        )
        assert status == 416 and b"InvalidRange" in body

        status, _, body = http_request(host, port, "GET", "/mybucket/missing.txt")
        assert status == 404 and b"NoSuchKey" in body

        status, headers, _ = http_request(host, port, "HEAD", "/mybucket/obj.txt")
        assert status == 200 and headers["ETag"].startswith('"')

        status, _, _ = http_request(host, port, "HEAD", "/mybucket")
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_s3_find_s3_key_with_empty_key() -> None:
    client = s3_client()
    assert s3._find_s3_key(client, "root1", "/", time.monotonic() + 5) is None
