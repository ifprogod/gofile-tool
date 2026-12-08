"""Archive zstd index: schema, integrity, and frames without member overlap."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive


def _zst_client(tmp_path: Path) -> Any:
    from tests.support.repo_client import InMemoryGofileRepoClient

    src = tmp_path / "zsrc"
    src.mkdir(exist_ok=True)
    (src / "a.txt").write_bytes(b"alpha" * 100)
    client = InMemoryGofileRepoClient()
    client.folders["z"] = {"id": "z", "name": "z", "type": "folder", "children": {}}
    archive.archive_upload(client, src, folder_id="z", compression="zst", with_index=True)
    return client


def _mutate_zst_index(client: Any, mutator: Any) -> str:
    index_item = next(
        item
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(archive.INDEX_SUFFIX)
    )
    url = str(index_item["link"])
    doc = json.loads(client.http_blobs[url].decode("utf-8"))
    mutator(doc)
    client.http_blobs[url] = json.dumps(doc).encode("utf-8")
    return url


def test_archive_zstd_index_schema_and_integrity_edges(tmp_path: Path) -> None:
    from tests.support.repo_client import FakeResp

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(chunks=[]))
    with pytest.raises(GofileError, match="no frame map"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o1")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(chunks=[1]))
    with pytest.raises(GofileError, match="Malformed zstd frame map"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o2")

    client = _zst_client(tmp_path)
    _mutate_zst_index(
        client,
        lambda doc: doc["chunks"][0].update(uncompressed_offset=10_000_000),
    )
    with pytest.raises(GofileError, match="no covering zstd frames"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o3")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(compression="gz"))
    with pytest.raises(GofileError, match="Unsupported `.gftidx` compression"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o4")

    client = _zst_client(tmp_path)
    archive_url = next(
        str(item["link"])
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"", {}) if url == archive_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Archive member range fetch failed with HTTP 200"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o5")

    client = _zst_client(tmp_path)
    archive_url = next(
        str(item["link"])
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    body = client.http_blobs[archive_url]
    client.http_blobs[archive_url] = b"not-a-zstd-frame" + body[len(b"not-a-zstd-frame") :]
    client.get_hook = None
    with pytest.raises(GofileError, match="Invalid compressed zstd frame"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o6")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc["chunks"][0].update(sha256="0" * 64))
    with pytest.raises(GofileError, match="Compressed frame failed verification"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o7")

    client = _zst_client(tmp_path)
    _mutate_zst_index(
        client,
        lambda doc: doc["members"]["a.txt"].update(
            size=int(doc["members"]["a.txt"]["size"]) + 20_000
        ),
    )
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o8")


def test_zstd_frame_with_no_member_overlap_is_ignored(tmp_path: Path) -> None:
    pytest.importorskip("zstandard")
    import zstandard as zstd

    client = _zst_client(tmp_path)
    archive_item = next(
        item
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    url = str(archive_item["link"])
    empty_frame = zstd.ZstdCompressor(level=3).compress(b"")
    client.http_blobs[url] = empty_frame

    def mutate(doc: dict[str, Any]) -> None:
        member = doc["members"]["a.txt"]
        doc["chunks"] = [
            {
                "offset": 0,
                "compressed_size": len(empty_frame),
                "uncompressed_offset": int(member["offset"]) + 1,
                "uncompressed_size": 0,
                "sha256": __import__("hashlib").sha256(b"").hexdigest(),
            }
        ]

    _mutate_zst_index(client, mutate)
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "no-overlap")
