"""WebDAV gateway: PROPFIND/OPTIONS/GET, PUT/MKCOL/DELETE, auth, protected methods, paths."""

from __future__ import annotations

import hashlib
import http.client
import threading
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import webdav
from tests.support.gateway import dav_client, http_request, raiser, raw_request, status_line


def test_webdav_propfind_options_and_get(tmp_path: Path) -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = http_request(host, port, "OPTIONS", "/")
        assert status == 200 and headers["DAV"] == "1"

        status, _, body = http_request(host, port, "PROPFIND", "/")
        assert status == 207
        xml = body.decode("utf-8")
        assert "<D:displayname>folder</D:displayname>" in xml
        assert "<D:getcontentlength>11</D:getcontentlength>" in xml

        status, _, body = http_request(host, port, "PROPFIND", "/", headers={"Depth": "0"})
        assert status == 207 and "note.txt" not in body.decode("utf-8")

        status, _, _ = http_request(host, port, "PROPFIND", "/missing")
        assert status == 404

        status, _, body = http_request(host, port, "GET", "/note.txt")
        assert status == 200 and body == b"dav payload"

        status, headers, body = http_request(
            host, port, "GET", "/note.txt", headers={"Range": "bytes=0-3"}
        )
        assert status == 206 and body == b"dav "[:4]
        assert headers["Content-Range"] == "bytes 0-3/11"

        status, _, _ = http_request(
            host, port, "GET", "/note.txt", headers={"Range": "bytes=999-1999"}
        )
        assert status == 416

        status, _, _ = http_request(host, port, "GET", "/missing.txt")
        assert status == 404

        status, _, body = http_request(host, port, "HEAD", "/note.txt")
        assert status == 200 and body == b""
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_put_mkcol_delete(tmp_path: Path) -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/upload.txt",
            headers={"Content-Length": "5"},
            body=b"hello",
        )
        assert status == 201
        assert client.folders["root1"]["children"]

        # Replacing an existing file answers 204.
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/upload.txt",
            headers={"Content-Length": "3"},
            body=b"abc",
        )
        assert status == 204
        status, _, body = http_request(host, port, "GET", "/upload.txt")
        assert status == 200 and body == b"abc"

        status, _, _ = http_request(host, port, "PUT", "/", headers={"Content-Length": "0"})
        assert status == 405

        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/orphan/child.txt",
            headers={"Content-Length": "1"},
            body=b"x",
        )
        assert status == 409

        status, _, _ = http_request(host, port, "MKCOL", "/newdir")
        assert status == 201

        status, _, _ = http_request(host, port, "MKCOL", "/newdir")
        assert status == 405

        status, _, _ = http_request(host, port, "MKCOL", "/")
        assert status == 405

        status, _, _ = http_request(host, port, "MKCOL", "/missing/child")
        assert status == 409

        status, _, _ = http_request(host, port, "DELETE", "/newdir")
        assert status == 204

        status, _, _ = http_request(host, port, "DELETE", "/")
        assert status == 403

        status, _, _ = http_request(host, port, "DELETE", "/missing")
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_replace_preserves_old_file_when_upload_fails() -> None:
    client = dav_client()
    client.upload = raiser(GofileError("NETWORK_ERROR", "upload failed"))
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, _ = http_request(
            host,
            port,
            "PUT",
            "/note.txt",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 502
        assert "file1" in client.files_by_id
        assert (
            client.http_blobs["https://store1.gofile.io/download/file1/note.txt"] == b"dav payload"
        )
        assert client.deleted == []
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    "failure",
    [GofileError("NETWORK_ERROR", "delete failed"), OSError("delete failed")],
)
def test_webdav_replace_keeps_new_file_if_old_delete_is_unconfirmed(
    failure: Exception,
) -> None:
    client = dav_client()
    client.delete = raiser(failure)
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(
            host,
            port,
            "PUT",
            "/note.txt",
            headers={"Content-Length": "3"},
            body=b"new",
        )
        assert status == 502 and b"duplicate versions" in body
        assert "file1" in client.files_by_id
        assert any(
            entry["name"] == "note.txt" and entry["size"] == 3
            for entry in client.files_by_id.values()
        )
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_authentication(tmp_path: Path) -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(
        client, "root1", port=0, auth_user="user", auth_secret="pass"
    )
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, headers, _ = http_request(host, port, "PROPFIND", "/")
        assert status == 401 and headers["WWW-Authenticate"] == 'Basic realm="gft-webdav"'

        basic = "Basic " + __import__("base64").b64encode(b"user:pass").decode("ascii")
        status, _, _ = http_request(host, port, "PROPFIND", "/", headers={"Authorization": basic})
        assert status == 207

        bearer = "Bearer pass"
        status, _, _ = http_request(host, port, "PROPFIND", "/", headers={"Authorization": bearer})
        assert status == 207

        bad = "Bearer nope"
        status, _, _ = http_request(host, port, "PROPFIND", "/", headers={"Authorization": bad})
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_intermediate_file_and_protected_methods(tmp_path: Path) -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Walking through a file component yields no target.
        status, _, _ = http_request(host, port, "GET", "/note.txt/child")
        assert status == 404

        # A folder href without a trailing slash gains one.
        status, _, body = http_request(host, port, "PROPFIND", "/folder")
        assert status == 207 and b"<D:href>/folder/</D:href>" in body

        # HEAD with a Range header returns 206 without a body.
        status, headers, body = http_request(
            host, port, "HEAD", "/note.txt", headers={"Range": "bytes=0-3"}
        )
        assert status == 206 and body == b""
        assert headers["Content-Range"] == "bytes 0-3/11"

        # An oversized PUT is rejected before the body is read.
        conn = http.client.HTTPConnection(host, port, timeout=15)
        try:
            conn.putrequest("PUT", "/huge.bin")
            conn.putheader("Content-Length", str(1024 * 1024 * 1024))
            conn.endheaders()
            resp = conn.getresponse()
            assert resp.status == 413
            resp.read()
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_protected_server_rejects_anonymous_methods(tmp_path: Path) -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0, auth_secret="pw")
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/note.txt"),
            ("PUT", "/x.txt"),
            ("MKCOL", "/newdir"),
            ("DELETE", "/note.txt"),
        ):
            status, _, _ = http_request(host, port, method, path)
            assert status == 401
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_resolves_file_inside_subfolder(tmp_path: Path) -> None:
    client = dav_client()
    payload = b"nested payload"
    entry = {
        "id": "file2",
        "name": "inner.txt",
        "type": "file",
        "size": len(payload),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
        "link": "https://store1.gofile.io/download/file2/inner.txt",
        "canAccess": True,
    }
    client.http_blobs[entry["link"]] = payload
    client.files_by_id["file2"] = entry
    client.folders["dir1"]["children"]["file2"] = entry

    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = http_request(host, port, "GET", "/folder/inner.txt")
        assert status == 200 and body == payload
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_hostile_paths_chunked_and_error_mapping() -> None:
    client = dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = server.server_address[0], server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/%2e%2e/note.txt"),
            ("PROPFIND", "/%2e%2e"),
            ("PUT", "/a:b.txt"),
            ("MKCOL", "/con"),
            ("DELETE", "/%2e%2e"),
            ("HEAD", "/a:b"),
        ):
            status, _, _ = http_request(host, port, method, path)
            assert status == 400, (method, path, status)

        chunked = (
            b"PUT /chunked.bin HTTP/1.1\r\nHost: h\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n0\r\n\r\n"
        )
        assert b"411" in status_line(raw_request(host, port, chunked))
        bad_len = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: abc\r\n\r\n"
        assert b"411" in status_line(raw_request(host, port, bad_len))
        neg_len = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: -1\r\n\r\n"
        assert b"411" in status_line(raw_request(host, port, neg_len))
        too_big = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 536870913\r\n\r\n"
        assert b"413" in status_line(raw_request(host, port, too_big))
        short = b"PUT /x.bin HTTP/1.1\r\nHost: h\r\nContent-Length: 50\r\n\r\nshort"
        assert b"400" in status_line(raw_request(host, port, short, half_close=True))
        assert not any(f["name"] in ("x.bin", "chunked.bin") for f in client.files_by_id.values())

        client.info = raiser(GofileError("NETWORK_ERROR", "boom"))
        assert http_request(host, port, "GET", "/note.txt")[0] == 502
        client.info = raiser(GofileError("RATE_LIMIT", "slow"))
        status, headers, _ = http_request(host, port, "GET", "/note.txt")
        assert status == 503 and headers.get("Retry-After") == "5"
        client.info = raiser(RuntimeError("bug"))
        status, _, body = http_request(host, port, "GET", "/note.txt")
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
