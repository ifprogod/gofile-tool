"""S3 gateway: listing, object access, multipart, access control, SigV4, hostile paths."""

from __future__ import annotations

import hashlib
import http.client
import threading
import time
from pathlib import Path

from gofile_tool.errors import GofileError
from gofile_tool.gateways import s3
from tests.support.gateway import (
    http_request,
    raiser,
    raw_request,
    s3_client,
    sigv4_headers,
    status_line,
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


def test_s3_gateway_put_delete_and_multipart(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/new/thing.bin",
            headers={"Content-Length": "4"},
            body=b"abcd",
        )
        assert status == 200 and headers["ETag"]

        status, _, body = http_request(host, port, "GET", "/mybucket")
        assert b"<Key>new/thing.bin</Key>" in body

        status, _, _ = http_request(host, port, "DELETE", "/mybucket/new/thing.bin")
        assert status == 204

        status, _, _ = http_request(host, port, "PUT", "/other/x", headers={"Content-Length": "1"})
        assert status == 404

        status, _, _ = http_request(host, port, "DELETE", "/other/x")
        assert status == 404

        # Multipart upload lifecycle.
        status, _, body = http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        assert status == 200 and b"<UploadId>" in body
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]

        status, _, _ = http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 200

        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/mp.bin?uploadId=bogus&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 404

        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>1</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 200 and b"CompleteMultipartUploadResult" in body

        status, _, body = http_request(host, port, "GET", "/mybucket/mp.bin")
        assert body == b"abc"

        # Completing an unknown upload id fails.
        status, _, _ = http_request(
            host,
            port,
            "POST",
            "/mybucket/mp.bin?uploadId=missing",
            headers={"Content-Length": "0"},
        )
        assert status == 404

        # Aborting an upload id is always accepted.
        status, _, _ = http_request(host, port, "DELETE", "/mybucket/mp.bin?uploadId=whatever")
        assert status == 204

        # An unsupported POST query is rejected.
        status, _, _ = http_request(host, port, "POST", "/mybucket/mp.bin?other=1")
        assert status == 400
    finally:
        server.shutdown()
        server.server_close()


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


def test_s3_gateway_folder_chain_reuse_and_edge_cases(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # The first PUT creates the folder chain, the second one reuses it.
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/file.bin",
            headers={"Content-Length": "2"},
            body=b"hi",
        )
        assert status == 200
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/other.bin",
            headers={"Content-Length": "2"},
            body=b"hi",
        )
        assert status == 200

        # Replacing an existing object deletes the previous revision first.
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/deep/nested/file.bin",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 200
        assert client.deleted

        # HEAD on a missing key is a 404.
        status, _, _ = http_request(host, port, "HEAD", "/mybucket/missing.bin")
        assert status == 404

        # A zero-byte object answers 200 without a body.
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/empty.bin",
            headers={"Content-Length": "0"},
        )
        assert status == 200
        status, _, body = http_request(host, port, "GET", "/mybucket/empty.bin")
        assert status == 200 and body == b""

        # An oversized payload is rejected before the body is read.
        conn = http.client.HTTPConnection(host, port, timeout=15)
        try:
            conn.putrequest("PUT", "/mybucket/huge.bin")
            conn.putheader("Content-Length", str(1024 * 1024 * 1024))
            conn.endheaders()
            resp = conn.getresponse()
            assert resp.status == 413
            resp.read()
        finally:
            conn.close()

        # POST to an unknown bucket is rejected.
        status, _, body = http_request(host, port, "POST", "/other/x?uploads")
        assert status == 404 and b"NoSuchBucket" in body

        # Deleting an existing key removes it remotely.
        status, _, _ = http_request(host, port, "DELETE", "/mybucket/deep/nested/file.bin")
        assert status == 204
        assert client.deleted
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_multipart_missing_part(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 200

        # Completing with a part number that was never uploaded fails.
        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>7</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 400 and b"InvalidPart" in body
    finally:
        server.shutdown()
        server.server_close()


def test_s3_find_s3_key_with_empty_key() -> None:
    client = s3_client()
    assert s3._find_s3_key(client, "root1", "/", time.monotonic() + 5) is None


def test_s3_gateway_multipart_replaces_existing_object(tmp_path: Path) -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "POST", "/mybucket/obj.txt?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            f"/mybucket/obj.txt?uploadId={upload_id}&partNumber=1",
            headers={"Content-Length": "4"},
            body=b"repl",
        )
        assert status == 200
        complete = (
            "<CompleteMultipartUpload>"
            "<Part><PartNumber>1</PartNumber></Part>"
            "</CompleteMultipartUpload>"
        ).encode("utf-8")
        status, _, body = http_request(
            host,
            port,
            "POST",
            f"/mybucket/obj.txt?uploadId={upload_id}",
            headers={"Content-Length": str(len(complete))},
            body=complete,
        )
        assert status == 200
        assert client.deleted

        # Deleting a key that does not exist is a no-op 204.
        before = len(client.deleted)
        status, _, _ = http_request(host, port, "DELETE", "/mybucket/never-existed.bin")
        assert status == 204
        assert len(client.deleted) == before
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


def test_s3_gateway_rejects_chunked_and_invalid_lengths() -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        chunked = (
            b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n"
        )
        assert b"411" in status_line(raw_request(host, port, chunked))
        bad_len = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: abc\r\n\r\n"
        assert b"411" in status_line(raw_request(host, port, bad_len))
        neg_len = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: -5\r\n\r\n"
        assert b"411" in status_line(raw_request(host, port, neg_len))
        too_big = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 536870913\r\n\r\n"
        assert b"413" in status_line(raw_request(host, port, too_big))
        short = b"PUT /mybucket/x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 100\r\n\r\nshort"
        assert b"400" in status_line(raw_request(host, port, short, half_close=True))
        assert "file2" not in client.files_by_id

        status, _, body = http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        upload_id = body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]
        status, _, body = http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={upload_id}&partNumber=abc",
            headers={"Content-Length": "1"},
            body=b"a",
        )
        assert status == 400 and b"InvalidArgument" in body
        chunked_complete = (
            f"POST /mybucket/mp.bin?uploadId={upload_id} HTTP/1.1\r\nHost: h\r\n"
            "Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
        ).encode("utf-8")
        assert b"411" in status_line(raw_request(host, port, chunked_complete))

        raw = f"PUT /mybucket/mp.bin?uploadId={upload_id}&partNumber=1 HTTP/1.1\r\nHost: h\r\nContent-Length: 50\r\n\r\nshort".encode(
            "utf-8"
        )
        assert b"400" in status_line(raw_request(host, port, raw, half_close=True))
    finally:
        server.shutdown()
        server.server_close()


def test_s3_gateway_multipart_order_and_etag_validation() -> None:
    client = s3_client()
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    e1 = hashlib.md5(b"abc", usedforsecurity=False).hexdigest()
    e2 = hashlib.md5(b"def", usedforsecurity=False).hexdigest()

    def start() -> str:
        status, _, body = http_request(host, port, "POST", "/mybucket/mp.bin?uploads")
        assert status == 200
        return body.decode("utf-8").split("<UploadId>")[1].split("</UploadId>")[0]

    def put_part(uid: str, num: int, data: bytes) -> None:
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            f"/mybucket/mp.bin?uploadId={uid}&partNumber={num}",
            headers={"Content-Length": str(len(data))},
            body=data,
        )
        assert status == 200

    def complete(uid: str, xml: str) -> tuple[int, bytes]:
        payload = xml.encode("utf-8")
        status, _, body = http_request(
            host,
            port,
            "POST",
            f"/mybucket/mp.bin?uploadId={uid}",
            headers={"Content-Length": str(len(payload))},
            body=payload,
        )
        return status, body

    try:
        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>2</PartNumber></Part>"
            "<Part><PartNumber>1</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"InvalidPartOrder" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>1</PartNumber></Part>"
            "<Part><PartNumber>1</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"InvalidPartOrder" in body

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            f'<Part><PartNumber>2</PartNumber><ETag>"{e2}"</ETag></Part>'
            "</CompleteMultipartUpload>",
        )
        assert status == 200 and b"CompleteMultipartUploadResult" in body
        status, _, body = http_request(host, port, "GET", "/mybucket/mp.bin")
        assert status == 200 and body == b"abcdef"

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            f'<Part><PartNumber>2</PartNumber><ETag>"{"0" * 32}"</ETag></Part>'
            "</CompleteMultipartUpload>",
        )
        assert status == 400 and b"ETag mismatch for part 2" in body

        uid = start()
        put_part(uid, 1, b"abc")
        put_part(uid, 2, b"def")
        status, body = complete(
            uid,
            f'<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>"{e1}"</ETag></Part>'
            "<Part><PartNumber>2</PartNumber></Part></CompleteMultipartUpload>",
        )
        assert status == 400 and b"Each listed part must include its ETag" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, body = complete(
            uid,
            "<CompleteMultipartUpload><Part><PartNumber>abc</PartNumber></Part>"
            "</CompleteMultipartUpload>",
        )
        assert status == 400 and b"Malformed PartNumber" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, _, body = http_request(
            host,
            port,
            "POST",
            f"/mybucket/other.bin?uploadId={uid}",
            headers={"Content-Length": "0"},
        )
        assert status == 404 and b"NoSuchUpload" in body

        uid = start()
        put_part(uid, 1, b"abc")
        status, _, _ = http_request(host, port, "DELETE", f"/mybucket/mp.bin?uploadId={uid}")
        assert status == 204

        status, _, _ = http_request(
            host, port, "PUT", "/mybucket/empty.bin", headers={"Content-Length": "0"}
        )
        assert status == 200
        status, _, body = http_request(host, port, "GET", "/mybucket/empty.bin")
        assert status == 200 and body == b""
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
