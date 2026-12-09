"""Pack upload validation, zero-disk buffer upload, shard striping, and inspect errors."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack
from tests.support.pack_manifest import (
    drop_remote,
    pack_manifest_url,
    read_manifest,
    upload_pack,
)
from tests.support.repo_client import DirectUnpackClient, FakeResp, InMemoryGofileRepoClient


def test_pack_upload_validation_single_pass_and_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = InMemoryGofileRepoClient()
    src = tmp_path / "payload.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 5))

    with pytest.raises(GofileError, match="chunk_size"):
        pack.pack_upload(client, src, chunk_size=1024)
    with pytest.raises(GofileError, match="workers"):
        pack.pack_upload(client, src, workers=0)
    with pytest.raises(GofileError, match="parity_shards"):
        pack.pack_upload(client, src, parity_shards=99)
    with pytest.raises(GofileError, match="regular file"):
        pack.pack_upload(client, tmp_path / "missing.bin")

    # R-09: a parity pack above the data-shard ceiling raises chunk_size instead of failing.
    monkeypatch.setattr(pack.manifest, "MAX_DATA_SHARDS", 1)
    monkeypatch.setattr(pack.send, "MAX_DATA_SHARDS", 1)
    limited = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=1
    )
    assert limited["part_count"] == 1
    assert limited["chunk_size"] == 2 * 1024 * 1024
    assert limited["warnings"] and "at most 1 data shards" in limited["warnings"][0]
    monkeypatch.undo()

    progress: list[tuple[int, int]] = []
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=1024 * 1024,
        single_pass=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert up["pack_version"] == 2
    assert up["sha256"] == up["merkle_sha256"]
    assert progress and progress[-1] == (src.stat().st_size, src.stat().st_size)

    # `folder_id=None` resolves the account root folder instead.
    up2 = pack.pack_upload(client, src, chunk_size=1024 * 1024)
    assert up2["ok"] is True and up2["pack_folder_id"]


def test_pack_zero_disk_buffer_upload_and_shard_striping(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    end = time.monotonic() + 30
    res = pack._upload_raw_buffer(client, b"hello-bytes", "x.bin", "root1", end, direct=True)
    assert res["file_id"] == "up1" and res["sha256"] == hashlib.sha256(b"hello-bytes").hexdigest()

    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.token = ""
    src = tmp_path / "shard.bin"
    src.write_bytes(os.urandom(2 * 1024 * 1024 + 11))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, parity_shards=2, shard_clients=[aux]
    )
    assert up["pack_version"] == 2
    assert aux.token == "tok-fresh"
    code = str(up["pack_folder_id"])
    doc = read_manifest(client, pack_manifest_url(client, code))
    shard_codes = {p.get("shard_code") for p in doc["parts"]}
    assert shard_codes and all(sc for sc in shard_codes)
    assert all(p.get("shard_code") for p in doc.get("parity", []))

    # Inspect resolves the shard folder and reports the shard part as present.
    insp = pack.pack_inspect(client, code)
    assert insp["missing_parts"] == []
    shard_code = next(sc for sc in shard_codes if sc)
    for key, entry in list(client.folders[shard_code]["children"].items()):
        if ".part." in str(entry["name"]):
            del client.folders[shard_code]["children"][key]
            break
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1
    assert insp2["healable"] is True

    # The zero-temp-disk unpack resolves shard parts through their shard folder.
    direct = DirectUnpackClient()
    direct.folders = client.folders
    direct.http_blobs = client.http_blobs
    direct.files_by_id = client.files_by_id
    restored = pack.pack_download(direct, code, tmp_path / "shard_out", direct_unpack=True)
    assert restored["ok"] is True
    assert (tmp_path / "shard_out" / "shard.bin").read_bytes() == src.read_bytes()


def test_pack_shard_target_falls_back_to_folder_id(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    aux = InMemoryGofileRepoClient()
    aux.folders = client.folders
    aux.http_blobs = client.http_blobs
    aux.files_by_id = client.files_by_id
    aux.info_code = ""
    src = tmp_path / "shard2.bin"
    src.write_bytes(os.urandom(1024 * 1024 + 3))
    up = pack.pack_upload(
        client, src, folder_id="root1", chunk_size=1024 * 1024, shard_clients=[aux]
    )
    code = str(up["pack_folder_id"])
    doc = read_manifest(client, pack_manifest_url(client, code))
    shard_codes = [p.get("shard_code") for p in doc["parts"] if p.get("shard_code")]
    assert shard_codes and all(sc in client.folders for sc in shard_codes)


def test_pack_inspect_error_branches(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_inspect(client, "empty")

    client.token = ""
    src, code, manifest_url = upload_pack(client, tmp_path, parity_shards=0)
    assert client.token == "tok-fresh"

    client.http_status_override[manifest_url] = 500
    with pytest.raises(GofileError, match="Remote fetch failed"):
        pack.pack_inspect(client, code)
    del client.http_status_override[manifest_url]

    # An empty chunk in the manifest stream is skipped.
    body = client.http_blobs[manifest_url]
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, body, {}, chunks=[b"", body]) if url == manifest_url else None
    )
    assert pack.pack_inspect(client, code)["ok"] is True
    client.get_hook = None

    # A remote entry without a usable name is ignored while indexing the pack.
    class OddWalkClient(InMemoryGofileRepoClient):
        def walk(
            self, code: str, *, password: str | None = None, **kw: Any
        ) -> list[dict[str, Any]]:
            items = list(super().walk(code, password=password, **kw))
            items.append({"name": None, "link": "https://store1.gofile.io/download/x/y"})
            return items

    odd = OddWalkClient()
    odd.folders = client.folders
    odd.http_blobs = client.http_blobs
    odd.files_by_id = client.files_by_id
    assert pack.pack_inspect(odd, code)["ok"] is True

    client.token = ""
    assert pack.pack_inspect(client, code)["ok"] is True
    assert client.token == "tok-fresh"

    insp = pack.pack_inspect(client, code)
    assert insp["signature_verified"] is False
    assert insp["pack_version"] == 1 and insp["healable"] is True

    drop_remote(client, code, ".part.000000")
    insp2 = pack.pack_inspect(client, code)
    assert len(insp2["missing_parts"]) == 1
