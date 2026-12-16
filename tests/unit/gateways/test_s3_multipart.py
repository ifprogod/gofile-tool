"""S3 gateway multipart upload: missing parts, object replacement, order, and ETags."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import s3
from tests.support.gateway import http_request, raiser, s3_client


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
        status, _, payload = http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 200 and payload == b"repl"

        # Deleting a key that does not exist is a no-op 204.
        before = len(client.deleted)
        status, _, _ = http_request(host, port, "DELETE", "/mybucket/never-existed.bin")
        assert status == 204
        assert len(client.deleted) == before
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    "failure_stage,failure",
    [
        ("upload", GofileError("NETWORK_ERROR", "upload failed")),
        ("delete", GofileError("NETWORK_ERROR", "delete failed")),
        ("delete", OSError("delete failed")),
    ],
)
def test_s3_multipart_replacement_failure_preserves_available_versions(
    failure_stage: str, failure: Exception
) -> None:
    client = s3_client()
    setattr(client, failure_stage, raiser(failure))
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "POST", "/mybucket/obj.txt?uploads")
        assert status == 200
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
        assert status == 502
        assert "file1" in client.files_by_id
        assert client.http_blobs["https://store1.gofile.io/download/file1/obj.txt"] == b"s3 payload"
        if failure_stage == "upload":
            assert client.deleted == []
            assert len(client.files_by_id) == 1
        else:
            assert b"duplicate versions" in body
            assert len(client.files_by_id) == 2
            assert any(entry["size"] == 4 for entry in client.files_by_id.values())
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
