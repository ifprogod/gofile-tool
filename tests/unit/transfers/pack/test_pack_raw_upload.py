"""Raw-file upload inside a pack: buffered, hardlink, and direct publication."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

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
