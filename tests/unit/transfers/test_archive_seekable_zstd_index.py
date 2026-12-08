"""Seekable zstd index: roundtrip, single-member range, rejection, truncated frame."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive
from tests.support.repo_client import FakeResp, InMemoryGofileRepoClient


def _indexed_zstd_source(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    # Larger than one 1 MiB seekable frame, including incompressible-ish bytes.
    (src / "big.bin").write_bytes(bytes(range(256)) * 10_000)
    return src


def test_seekable_zstd_index_roundtrip_and_single_member_range(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    client.folders["zst-idx"] = {
        "id": "zst-idx",
        "name": "zst-idx",
        "type": "folder",
        "children": {},
    }
    uploaded = archive.archive_upload(
        client, src, folder_id="zst-idx", compression="zst", with_index=True
    )
    assert uploaded["compression"] == "zst"
    assert uploaded["indexed_members"] == 2

    names = {str(item["name"]) for item in client.folders["zst-idx"]["children"].values()}
    assert names == {"src.tar.zst", "src.tar.zst.gftidx.json"}
    index_item = next(
        item
        for item in client.folders["zst-idx"]["children"].values()
        if str(item["name"]).endswith(archive.INDEX_SUFFIX)
    )
    index_doc = json.loads(client.http_blobs[str(index_item["link"])].decode("utf-8"))
    assert index_doc["compression"] == "zst"
    assert index_doc["seekable"] is True
    assert len(index_doc["chunks"]) >= 3
    assert index_doc["chunks"][0]["uncompressed_offset"] == 0

    ranges: list[str] = []
    original_get = client.session
    inner = original_get()

    class RecordingSession:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, url: str, headers: dict[str, str] | None = None, **kw: Any) -> Any:
            if headers and "Range" in headers:
                ranges.append(str(headers["Range"]))
            return inner.get(url, headers=headers, **kw)

    client.session = lambda: RecordingSession()  # type: ignore[method-assign]
    try:
        out = tmp_path / "single"
        result = archive.archive_extract_member(client, "zst-idx", "pkg/mod.py", out)
        assert result["verified"] is True
        assert (out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()
        big_out = tmp_path / "big"
        big_result = archive.archive_extract_member(client, "zst-idx", "big.bin", big_out)
        assert big_result["size"] == 2_560_000
        assert (big_out / "big.bin").read_bytes() == (src / "big.bin").read_bytes()
    finally:
        client.session = original_get  # type: ignore[method-assign]
    assert ranges, "seekable extraction must issue Range requests"
    # One small member is covered by one frame, not the whole archive.
    first_lo, first_hi = ranges[0].removeprefix("bytes=").split("-", 1)
    assert int(first_hi) - int(first_lo) < 200_000

    full_out = tmp_path / "full"
    full = archive.archive_download(client, "zst-idx", full_out)
    assert full["extracted_count"] == 2
    assert (full_out / "big.bin").read_bytes() == (src / "big.bin").read_bytes()


def test_zstd_index_rejects_encryption_and_pack(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    with pytest.raises(GofileError, match="without encryption/pack"):
        archive.archive_upload(
            client,
            src,
            folder_id="root1",
            compression="zst",
            with_index=True,
            passphrase="secret",
        )
    with pytest.raises(GofileError, match="without encryption/pack"):
        archive.archive_upload(
            client,
            src,
            folder_id="root1",
            compression="zst",
            with_index=True,
            chunk_size=1024,
        )
    with pytest.raises(GofileError, match="compression='none'` or `compression='zst"):
        archive.archive_upload(client, src, folder_id="root1", compression="gz", with_index=True)


def test_seekable_zstd_truncated_frame_cleans_part(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    client.folders["zst-trunc"] = {
        "id": "zst-trunc",
        "name": "zst",
        "type": "folder",
        "children": {},
    }
    archive.archive_upload(client, src, folder_id="zst-trunc", compression="zst", with_index=True)
    archive_item = next(
        item
        for item in client.folders["zst-trunc"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    url = str(archive_item["link"])
    body = client.http_blobs[url]
    client.get_hook = lambda u, headers, kw: (
        FakeResp(206, body[:11], {}) if u == url and "Range" in headers else None
    )
    out = tmp_path / "truncated"
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "zst-trunc", "big.bin", out)
    assert [p for p in out.rglob("*.part")] == []
