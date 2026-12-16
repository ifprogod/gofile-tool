"""S3 gateway PUT and DELETE, folder-chain reuse, and body-length validation."""

from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import s3
from tests.support.gateway import (
    http_request,
    raiser,
    raw_request,
    s3_client,
    status_line,
)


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

        # Upload the replacement before deleting the previous revision.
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
        status, _, body = http_request(host, port, "GET", "/mybucket/deep/nested/file.bin")
        assert status == 200 and body == b"new"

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


def test_s3_replace_preserves_old_object_when_upload_fails() -> None:
    client = s3_client()
    client.upload = raiser(GofileError("NETWORK_ERROR", "upload failed"))
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/mybucket/obj.txt",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 502
        assert "file1" in client.files_by_id
        assert client.http_blobs["https://store1.gofile.io/download/file1/obj.txt"] == b"s3 payload"
        assert client.deleted == []
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    "failure",
    [GofileError("NETWORK_ERROR", "delete failed"), OSError("delete failed")],
)
def test_s3_replace_keeps_new_object_if_old_delete_is_unconfirmed(failure: Exception) -> None:
    client = s3_client()
    client.delete = raiser(failure)
    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(
            host,
            port,
            "PUT",
            "/mybucket/obj.txt",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 502 and b"duplicate versions" in body
        assert "file1" in client.files_by_id
        assert any(
            entry["name"] == "obj.txt" and entry["size"] == 3
            for entry in client.files_by_id.values()
        )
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
