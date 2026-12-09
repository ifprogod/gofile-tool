"""S3 gateway access control, SigV4 verification, and hostile-path error mapping."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from gofile_tool.errors import GofileError
from gofile_tool.gateways import s3
from tests.support.gateway import (
    http_request,
    raiser,
    s3_client,
    sigv4_headers,
)


def test_s3_gateway_access_control(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0, access_key="AK")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 403 and b"AccessDenied" in body

        status, _, _ = http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK"}
        )
        assert status == 200

        status, _, body = http_request(
            host,
            port,
            "GET",
            "/mybucket/obj.txt",
            headers={"Authorization": "AWS4-HMAC-SHA256 Credential=AK/20240101/us-east-1/s3/aws4"},
        )
        # An unsigned SigV4 header is never trusted without a configured secret key.
        assert status == 403 and b"AccessDenied" in body

        status, _, _ = http_request(host, port, "HEAD", "/mybucket/obj.txt")
        assert status == 403

        status, _, _ = http_request(host, port, "PUT", "/mybucket/x")
        assert status == 403

        status, _, _ = http_request(host, port, "POST", "/mybucket/x?uploads")
        assert status == 403

        status, _, _ = http_request(host, port, "DELETE", "/mybucket/x")
        assert status == 403
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_sigv4_verification() -> None:
    client = s3_client()
    server = s3.create_s3_gateway(
        client, "root1", bucket_name="mybucket", port=0, access_key="AK", secret_key="SK"
    )
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    authority = f"{host}:{port}"
    try:
        assert http_request(host, port, "GET", "/mybucket/obj.txt")[0] == 403
        assert (
            http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK"}
            )[0]
            == 403
        )
        assert (
            http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Bearer AK:SK"}
            )[0]
            == 200
        )
        assert (
            http_request(
                host, port, "GET", "/mybucket/obj.txt", headers={"Authorization": "Basic xyz"}
            )[0]
            == 403
        )

        good = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        status, _, body = http_request(host, port, "GET", "/mybucket/obj.txt", headers=good)
        assert status == 200 and body == b"s3 payload"

        for bad in ("0" * 64, "f" * 64, "abc"):
            hdrs = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK", signature=bad)
            assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=hdrs)[0] == 403

        wrong_secret = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "WRONG")
        assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=wrong_secret)[0] == 403

        wrong_key = sigv4_headers(
            "GET", "/mybucket/obj.txt", authority, "AK", "SK", credential_key="OTHER"
        )
        assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=wrong_key)[0] == 403

        no_date = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        del no_date["x-amz-date"]
        assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=no_date)[0] == 403

        no_hash = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        del no_hash["x-amz-content-sha256"]
        assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=no_hash)[0] == 403

        tampered = sigv4_headers("GET", "/mybucket/obj.txt", authority, "AK", "SK")
        tampered["x-amz-date"] = "20240102T000000Z"
        assert http_request(host, port, "GET", "/mybucket/obj.txt", headers=tampered)[0] == 403

        signed_query = sigv4_headers("POST", "/mybucket/mp.bin?uploads", authority, "AK", "SK")
        status, _, body = http_request(
            host, port, "POST", "/mybucket/mp.bin?uploads", headers=signed_query
        )
        assert status == 200 and b"<UploadId>" in body

        signed_put = sigv4_headers(
            "PUT",
            "/mybucket/signed.bin",
            authority,
            "AK",
            "SK",
            payload_hash=hashlib.sha256(b"hello").hexdigest(),
        )
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/signed.bin",
            headers={**signed_put, "Content-Length": "5"},
            body=b"hello",
        )
        assert status == 200
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_hostile_paths_and_error_mapping() -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/mybucket/%2e%2e"),
            ("GET", "/mybucket/a:b"),
            ("GET", "/mybucket/x%00y"),
            ("PUT", "/mybucket/%2e%2e/evil.txt"),
            ("DELETE", "/mybucket/con.txt"),
            ("HEAD", "/mybucket/a:b"),
        ):
            status, _, _ = http_request(host, port, method, path)
            assert status == 400, (method, path, status)

        client.walk = raiser(GofileError("NETWORK_ERROR", "boom"))
        status, _, body = http_request(host, port, "GET", "/mybucket")
        assert status == 502 and b"BadGateway" in body
        client.walk = raiser(GofileError("RATE_LIMIT", "slow"))
        status, _, body = http_request(host, port, "GET", "/mybucket")
        assert status == 503 and b"SlowDown" in body
        client.walk = raiser(RuntimeError("bug"))
        status, _, body = http_request(host, port, "GET", "/mybucket")
        assert status == 500 and b"InternalError" in body

        handler_cls = server.RequestHandlerClass
        stub = handler_cls.__new__(handler_cls)
        stub._responded = True
        stub.close_connection = False
        handler_cls.do_GET(stub)
        assert stub.close_connection is True
    finally:
        server.shutdown()
        server.server_close()
