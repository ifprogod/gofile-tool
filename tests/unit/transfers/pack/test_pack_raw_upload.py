"""Raw-file upload inside a pack: buffered, hardlink, and direct publication."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.transfers import pack
from tests.support.gateway import raiser, s3_client


def test_upload_raw_file_buffered_link_and_direct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = s3_client()
    end = time.monotonic() + 30
    src = tmp_path / "blob.bin"
    src.write_bytes(b"hello-file")
    res = pack._upload_raw_file(client, src, "named.bin", "root1", end, direct=False)
    assert res["md5"] == hashlib.md5(b"hello-file", usedforsecurity=False).hexdigest()
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert any(f["name"] == "named.bin" for f in client.files_by_id.values())

    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    res = pack._upload_raw_file(client, empty, "empty.bin", "root1", end, direct=False)
    assert res["md5"] == hashlib.md5(b"", usedforsecurity=False).hexdigest()

    monkeypatch.setattr(os, "link", raiser(OSError("no hard links")))
    res = pack._upload_raw_file(client, src, "copied.bin", "root1", end, direct=False)
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert any(f["name"] == "copied.bin" for f in client.files_by_id.values())
    monkeypatch.undo()

    res = pack._upload_raw_file(client, src, "direct.bin", "root1", end, direct=True)
    assert res["file_id"] == "up1"
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert res["md5"] == hashlib.md5(b"hello-file", usedforsecurity=False).hexdigest()


def test_upload_raw_file_copies_without_os_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = s3_client()
    end = time.monotonic() + 30
    src = tmp_path / "blob.bin"
    src.write_bytes(b"hello-file")
    monkeypatch.delattr(os, "link")
    res = pack._upload_raw_file(client, src, "copied.bin", "root1", end, direct=False)
    assert res["sha256"] == hashlib.sha256(b"hello-file").hexdigest()
    assert any(f["name"] == "copied.bin" for f in client.files_by_id.values())


def test_upload_raw_buffer_rejects_md5_mismatch() -> None:
    """A server-reported MD5 that differs from the payload must fail the upload."""
    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.pack.transport import _upload_raw_buffer

    class _BadClient:
        token = "tok"
        deadline = 60.0

        def upload(self, _path: object, **_kw: Any) -> dict[str, Any]:
            return {"file_id": "f1", "md5": "0" * 32, "link": "https://x/f1"}

        def remaining(self, end: float) -> float:
            return end

    with pytest.raises(GofileError) as excinfo:
        _upload_raw_buffer(_BadClient(), b"payload-bytes", "p.bin", "root1", 60.0, direct=False)
    assert excinfo.value.code == "INTEGRITY_ERROR"
    assert "MD5 mismatch" in str(excinfo.value)


def test_upload_raw_buffer_accepts_missing_or_matching_md5(tmp_path: Path) -> None:
    """No server MD5 falls back to the local digest; a matching one is accepted."""
    from gofile_tool.transfers.pack.transport import _upload_raw_buffer

    payload = b"payload-bytes"
    local_md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()

    class _NoMd5Client:
        token = "tok"
        deadline = 60.0

        def upload(self, _path: object, **_kw: Any) -> dict[str, Any]:
            return {"file_id": "f1", "link": "https://x/f1"}

        def remaining(self, end: float) -> float:
            return end

    res = _upload_raw_buffer(_NoMd5Client(), payload, "p.bin", "root1", 60.0, direct=False)
    assert res["md5"] == local_md5

    class _MatchClient(_NoMd5Client):
        def upload(self, _path: object, **_kw: Any) -> dict[str, Any]:
            return {"file_id": "f1", "md5": local_md5, "link": "https://x/f1"}

    res = _upload_raw_buffer(_MatchClient(), payload, "p.bin", "root1", 60.0, direct=False)
    assert res["md5"] == local_md5


def test_upload_bytes_zero_disk_checks_server_md5() -> None:
    """The direct (zero-disk) path must verify the server-echoed MD5 too."""
    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.pack.transport import _upload_bytes_zero_disk

    payload = b"direct-payload"
    local_md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()

    class _Resp:
        def __init__(self, md5: str) -> None:
            self._md5 = md5
            self.status_code = 200

        def json(self) -> dict[str, Any]:
            return {"status": "ok", "data": {"id": "fid", "md5": self._md5}}

        def __enter__(self) -> "_Resp":
            return self

        def __exit__(self, *_exc: object) -> bool:
            return False

    class _Session:
        def __init__(self, md5: str) -> None:
            self._md5 = md5

        def post(self, *_a: Any, **_k: Any) -> _Resp:
            return _Resp(self._md5)

        def __enter__(self) -> "_Session":
            return self

        def __exit__(self, *_exc: object) -> bool:
            return False

    class _Client:
        token = "tok"
        deadline = 60.0

        def __init__(self, md5: str) -> None:
            self._md5 = md5

        def session(self) -> _Session:
            return _Session(self._md5)

        def remaining(self, end: float) -> float:
            return end

    res = _upload_bytes_zero_disk(_Client(local_md5), payload, "p.bin", "root1", 60.0)
    assert res["md5"] == local_md5 and res["file_id"] == "fid"

    with pytest.raises(GofileError) as excinfo:
        _upload_bytes_zero_disk(_Client("f" * 32), payload, "p.bin", "root1", 60.0)
    assert excinfo.value.code == "INTEGRITY_ERROR"
    assert "MD5 mismatch" in str(excinfo.value)


def test_pack_extra_bytes_mirrors_parity_and_chunk_raise() -> None:
    """Byte-cap preflights must budget padded parity exactly as pack-upload sends it."""
    from gofile_tool.transfers.pack.send import MAX_DATA_SHARDS, MIN_CHUNK_BYTES, pack_extra_bytes

    assert pack_extra_bytes(10, MIN_CHUNK_BYTES, 0) == 0  # no parity, nothing extra
    assert pack_extra_bytes(0, MIN_CHUNK_BYTES, 4) == 0  # empty source sends nothing
    assert pack_extra_bytes(1, MIN_CHUNK_BYTES, 4) == 4 * MIN_CHUNK_BYTES
    # Too many data shards: the chunk size is raised, so parity grows with it.
    total = MAX_DATA_SHARDS * MIN_CHUNK_BYTES + 1
    needed = -(-total // MAX_DATA_SHARDS)  # ceil division, as in _plan_pack_parts
    raised = -(-needed // MIN_CHUNK_BYTES) * MIN_CHUNK_BYTES
    assert pack_extra_bytes(total, MIN_CHUNK_BYTES, 3) == 3 * raised
