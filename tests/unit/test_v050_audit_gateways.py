"""Regression tests for the gateway audit findings N-08 (streamed GET bodies) and N-09.

A gateway GET used to fetch the whole object into memory before writing it to the
socket (RSS 237 MB after a 64 MiB GET). Bodies are now relayed in bounded windows:
the first window is fetched before the status line, so a store failure still becomes
502/503, and a failure after the headers closes the connection instead of hanging.
A `.gftpack` manifest that is not valid JSON is reported as `SCHEMA_ERROR`.
"""

from __future__ import annotations

import http.client
import threading
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import http_stream, range_util, s3, webdav
from tests.unit.test_v030_wave3_gateways_ecosystem import (
    GatewayClient,
    _dav_client,
    _http_request,
    _raiser,
    _s3_client,
)


def _serve(server: Any) -> tuple[str, int]:
    host, port = server.server_address[0], server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return str(host), int(port)


def _range_recorder(client: GatewayClient) -> list[str]:
    ranges: list[str] = []

    def record(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        ranges.append(str(headers.get("Range")))
        return None

    client.get_hook = record
    return ranges


def test_http_gateway_streams_get_in_bounded_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = GatewayClient()
    payload = b"0123456789" * 5
    src = tmp_path / "movie.mp4"
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    ranges = _range_recorder(client)
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 16)

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = _serve(server)
    try:
        status, headers, body = _http_request(host, port, "GET", "/movie.mp4")
        assert status == 200 and body == payload
        assert headers["Content-Length"] == "50"
        assert ranges == ["bytes=0-15", "bytes=16-31", "bytes=32-47", "bytes=48-49"]

        ranges.clear()
        status, headers, body = _http_request(
            host, port, "GET", "/movie.mp4", headers={"Range": "bytes=5-40"}
        )
        assert status == 206 and body == payload[5:41]
        assert headers["Content-Range"] == "bytes 5-40/50"
        assert ranges == ["bytes=5-20", "bytes=21-36", "bytes=37-40"]

        ranges.clear()
        status, _, body = _http_request(host, port, "HEAD", "/movie.mp4")
        assert status == 200 and body == b"" and ranges == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_gateway_midstream_failure_truncates_the_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = GatewayClient()
    payload = b"0123456789" * 5
    src = tmp_path / "movie.mp4"
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 16)
    calls = {"n": 0}

    def flaky(self: Any, offset: int, length: int) -> bytes:
        calls["n"] += 1
        if calls["n"] == 1:
            return payload[offset : offset + length]
        raise GofileError("NETWORK_ERROR", "store vanished")

    monkeypatch.setattr(range_util.RemoteVirtualFile, "read_range", flaky)

    server = http_stream.create_http_gateway(client, "root1", port=0)
    host, port = _serve(server)
    try:
        with pytest.raises(http.client.IncompleteRead) as err:
            _http_request(host, port, "GET", "/movie.mp4")
        assert err.value.partial == payload[:16]
        assert calls["n"] == 2
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_streams_get_in_bounded_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _dav_client()
    ranges = _range_recorder(client)
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 4)

    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = _serve(server)
    try:
        status, headers, body = _http_request(host, port, "GET", "/note.txt")
        assert status == 200 and body == b"dav payload"
        assert headers["Content-Length"] == "11"
        assert ranges == ["bytes=0-3", "bytes=4-7", "bytes=8-10"]

        ranges.clear()
        status, headers, body = _http_request(
            host, port, "GET", "/note.txt", headers={"Range": "bytes=2-6"}
        )
        assert status == 206 and body == b"v pay"
        assert headers["Content-Range"] == "bytes 2-6/11"
        assert ranges == ["bytes=2-5", "bytes=6-6"]

        ranges.clear()
        status, _, body = _http_request(host, port, "HEAD", "/note.txt")
        assert status == 200 and body == b"" and ranges == []
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_first_window_failure_becomes_a_status_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _dav_client()
    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = _serve(server)
    try:
        monkeypatch.setattr(
            range_util, "fetch_remote_slice", _raiser(GofileError("RATE_LIMIT", "slow"))
        )
        status, headers, _ = _http_request(host, port, "GET", "/note.txt")
        assert status == 503 and headers.get("Retry-After") == "5"

        monkeypatch.setattr(
            range_util, "fetch_remote_slice", _raiser(GofileError("NETWORK_ERROR", "boom"))
        )
        assert _http_request(host, port, "GET", "/note.txt")[0] == 502
        assert (
            _http_request(host, port, "GET", "/note.txt", headers={"Range": "bytes=0-3"})[0] == 502
        )
    finally:
        server.shutdown()
        server.server_close()


def test_webdav_midstream_failure_truncates_the_body(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _dav_client()
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 4)
    real = range_util.fetch_remote_slice
    calls = {"n": 0}

    def flaky(c: Any, link: str, offset: int, length: int) -> bytes:
        calls["n"] += 1
        if calls["n"] == 1:
            return real(c, link, offset, length)
        raise GofileError("NETWORK_ERROR", "store vanished")

    monkeypatch.setattr(range_util, "fetch_remote_slice", flaky)

    server = webdav.create_webdav_gateway(client, "root1", port=0)
    host, port = _serve(server)
    try:
        with pytest.raises(http.client.IncompleteRead) as err:
            _http_request(host, port, "GET", "/note.txt")
        assert err.value.partial == b"dav "
        assert calls["n"] == 2
    finally:
        server.shutdown()
        server.server_close()


def test_s3_streams_get_in_bounded_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _s3_client()
    ranges = _range_recorder(client)
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 4)

    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = _serve(server)
    try:
        status, headers, body = _http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 200 and body == b"s3 payload"
        assert headers["Content-Length"] == "10"
        assert ranges == ["bytes=0-3", "bytes=4-7", "bytes=8-9"]

        ranges.clear()
        status, headers, body = _http_request(
            host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=1-5"}
        )
        assert status == 206 and body == b"3 pay"
        assert headers["Content-Range"] == "bytes 1-5/10"
        assert ranges == ["bytes=1-4", "bytes=5-5"]
    finally:
        server.shutdown()
        server.server_close()


def test_s3_first_window_failure_and_midstream_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _s3_client()
    monkeypatch.setattr(range_util, "STREAM_WINDOW_BYTES", 4)
    real = range_util.fetch_remote_slice

    server = s3.create_s3_gateway(client, "root1", bucket_name="mybucket", port=0)
    host, port = _serve(server)
    try:
        monkeypatch.setattr(
            range_util, "fetch_remote_slice", _raiser(GofileError("NETWORK_ERROR", "boom"))
        )
        assert _http_request(host, port, "GET", "/mybucket/obj.txt")[0] == 502
        assert (
            _http_request(host, port, "GET", "/mybucket/obj.txt", headers={"Range": "bytes=0-3"})[0]
            == 502
        )

        monkeypatch.setattr(range_util, "fetch_remote_slice", _raiser(RuntimeError("bug")))
        status, _, body = _http_request(host, port, "GET", "/mybucket/obj.txt")
        assert status == 500 and b"Gateway request failed" in body

        calls = {"n": 0}

        def flaky(c: Any, link: str, offset: int, length: int) -> bytes:
            calls["n"] += 1
            if calls["n"] == 1:
                return real(c, link, offset, length)
            raise GofileError("NETWORK_ERROR", "store vanished")

        monkeypatch.setattr(range_util, "fetch_remote_slice", flaky)
        with pytest.raises(http.client.IncompleteRead) as err:
            _http_request(host, port, "GET", "/mybucket/obj.txt")
        assert err.value.partial == b"s3 p"
        assert calls["n"] == 2
    finally:
        server.shutdown()
        server.server_close()


def test_iter_remote_slices_and_iter_range_edge_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GatewayClient()
    payload = b"0123456789" * 3
    url = "https://store1.gofile.io/download/x/blob.bin"
    client.http_blobs[url] = payload

    assert list(range_util.iter_remote_slices(client, url, 0, 0)) == []
    pieces = list(range_util.iter_remote_slices(client, url, 3, 10, window=4))
    assert [len(p) for p in pieces] == [4, 4, 2]
    assert b"".join(pieces) == payload[3:13]

    # A window that is shorter than requested is resumed from the next byte.
    real = range_util.fetch_remote_slice
    seen: list[tuple[int, int]] = []

    def short(c: Any, link: str, offset: int, length: int) -> bytes:
        seen.append((offset, length))
        return real(c, link, offset, min(length, 3))

    monkeypatch.setattr(range_util, "fetch_remote_slice", short)
    assert b"".join(range_util.iter_remote_slices(client, url, 0, 10)) == payload[:10]
    assert seen == [(0, 10), (3, 7), (6, 4), (9, 1)]

    monkeypatch.setattr(range_util, "fetch_remote_slice", lambda *a, **k: b"")
    with pytest.raises(GofileError, match="Remote slice ended early at offset 0") as err:
        list(range_util.iter_remote_slices(client, url, 0, 4))
    assert err.value.code == "NETWORK_ERROR"

    monkeypatch.setattr(range_util, "fetch_remote_slice", short)
    vf = range_util.RemoteVirtualFile(
        client, name="blob.bin", size=len(payload), mode="raw", link=url
    )
    assert list(vf.iter_range(-1, 4)) == []
    assert list(vf.iter_range(0, 0)) == []
    assert list(vf.iter_range(len(payload), 4)) == []
    assert b"".join(vf.iter_range(2, 8, window=3)) == payload[2:10]

    monkeypatch.setattr(range_util.RemoteVirtualFile, "read_range", lambda self, o, n: b"")
    with pytest.raises(GofileError, match="Remote read ended early at offset 4") as err2:
        list(vf.iter_range(4, 4))
    assert err2.value.code == "NETWORK_ERROR"


def test_gateway_catalog_rejects_a_malformed_pack_manifest(tmp_path: Path) -> None:
    client = GatewayClient()
    client.folders["packdir"] = {
        "id": "packdir",
        "name": "packdir",
        "type": "folder",
        "children": {},
    }
    msrc = tmp_path / "big.bin.gftpack.json"
    msrc.write_bytes(b"{not json")
    client.upload(msrc, folder_id="packdir")
    with pytest.raises(GofileError) as err:
        range_util.build_virtual_catalog(client, "packdir")
    assert err.value.code == "SCHEMA_ERROR"
