"""HTTP and filesystem faults at transfer boundaries."""

from unittest.mock import Mock

import pytest
import requests

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from tests.support.http import Response, network, partial


@pytest.mark.parametrize(
    "change,code",
    [
        ({"canAccess": False}, "ACCESS_DENIED"),
        ({"size": -1}, "SCHEMA_ERROR"),
        ({"size": True}, "SCHEMA_ERROR"),
    ],
)
def test_metadata_fail_closed(g, metadata, tmp_path, change, code):
    assert g._get_one({**metadata, **change}, tmp_path)["error"]["code"] == code


@pytest.mark.parametrize("status", [403, 429, 500, 416])
def test_http_failure_statuses(monkeypatch, g, metadata, tmp_path, status):
    network(monkeypatch, g, [Response(status=status)])
    assert not g._get_one(metadata, tmp_path)["ok"]


def test_redirect_success_and_limit(monkeypatch, g, metadata, tmp_path):
    network(monkeypatch, g, [Response(status=302, headers={"Location": "/next"}), Response()])
    assert g._get_one(metadata, tmp_path)["ok"]
    (tmp_path / "test.bin").unlink()
    network(monkeypatch, g, [Response(status=302, headers={"Location": "/loop"}) for _ in range(6)])
    assert g._get_one(metadata, tmp_path)["error"]["code"] == "SCHEMA_ERROR"


def test_compressed_transfer_rejected(monkeypatch, g, metadata, tmp_path):
    network(monkeypatch, g, [Response(headers={"Content-Encoding": "gzip"})])
    assert g._get_one(metadata, tmp_path)["error"]["code"] == "INTEGRITY_ERROR"


def test_empty_chunks_and_corrupt_full_partial(monkeypatch, g, metadata, tmp_path):
    partial(tmp_path, metadata, b"bad")
    response = Response()
    response.iter_content = lambda n: iter([b"", b"abc"])
    network(monkeypatch, g, [response])
    assert g._get_one(metadata, tmp_path)["ok"]


def test_manifest_io_failure_restarts(monkeypatch, g, metadata, tmp_path):
    partial(tmp_path, metadata, b"a")
    monkeypatch.setattr(SafeStore, "read_manifest", Mock(side_effect=OSError("denied")))
    network(monkeypatch, g, [Response()])
    assert g._get_one(metadata, tmp_path)["ok"]


def test_storage_io_failure_structured(monkeypatch, g, metadata, tmp_path):
    monkeypatch.setattr(SafeStore, "write_manifest", Mock(side_effect=OSError("disk full")))
    assert g._get_one(metadata, tmp_path)["error"]["code"] == "FILESYSTEM_ERROR"


def test_destination_created_during_network(monkeypatch, g, metadata, tmp_path):
    session = network(monkeypatch, g, [])

    def get(*args, **kwargs):
        (tmp_path / "test.bin").write_bytes(b"do-not-replace")
        return Response()

    session.get.side_effect = get
    assert g._get_one(metadata, tmp_path)["error"]["code"] == "COLLISION"


def test_partial_completed_while_server_returns_416(monkeypatch, g, metadata, tmp_path):
    partial(tmp_path, metadata, b"a")
    session = network(monkeypatch, g, [])

    def get(*args, **kwargs):
        (tmp_path / "test.bin.part").write_bytes(b"abc")
        return Response(status=416)

    session.get.side_effect = get
    assert g._get_one(metadata, tmp_path)["ok"]


def test_final_integrity_check_detects_external_tamper(monkeypatch, g, metadata, tmp_path):
    network(monkeypatch, g, [Response()])
    original = SafeStore.open
    reads = [0]

    def open_checked(store, suffix="", mode="rb"):
        if suffix == ".part" and mode == "rb":
            reads[0] += 1
            # Trigger on the final validation read after successful stream validation.
            if reads[0] == 6:
                (tmp_path / "test.bin.part").write_bytes(b"bad")
        return original(store, suffix, mode)

    monkeypatch.setattr(SafeStore, "open", open_checked)
    result = g._get_one(metadata, tmp_path)
    assert not result["ok"]


@pytest.mark.parametrize("kind", ["invalid-path", "transport", "schema", "page"])
def test_upload_failures_and_link(monkeypatch, g, tmp_path, kind):
    source = tmp_path / "source"
    source.write_bytes(b"abc")
    if kind == "invalid-path":
        with pytest.raises(GofileError):
            g.upload(tmp_path / "missing")
        return
    session = network(monkeypatch, g, [])
    if kind == "transport":
        session.post.side_effect = requests.ConnectionError("interrupted")
    else:
        session.post.return_value = Response(
            payload={
                "status": "ok",
                "data": {}
                if kind == "schema"
                else {"id": "file", "downloadPage": "https://gofile.io/d/file"},
            }
        )
    if kind == "page":
        assert g.upload(source, folder_id="folder")["link"] == "https://gofile.io/d/file"
    else:
        with pytest.raises(GofileError):
            g.upload(source)


def test_provider_md5_works_when_security_md5_is_forbidden(monkeypatch, g, metadata, tmp_path):
    """MD5 is provider compatibility metadata, not an authenticity guarantee."""
    import hashlib
    import io

    from gofile_tool.filesystem import source

    original = hashlib.md5

    def fips_md5(data=b"", *, usedforsecurity=True):
        if usedforsecurity:
            raise ValueError("MD5 disabled for security use")
        return original(data, usedforsecurity=False)

    monkeypatch.setattr(hashlib, "md5", fips_md5)
    hashes = source.hashes(io.BytesIO(b"abc"), 100, lambda end: None)
    assert hashes["md5"] == original(b"abc").hexdigest()
    network(monkeypatch, g, [Response()])
    result = g._get_one(metadata, tmp_path)
    assert result["ok"] and result["md5_ok"]
