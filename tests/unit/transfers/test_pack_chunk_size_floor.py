"""Pack upload raises the chunk size instead of failing when parity needs more shards."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from gofile_tool.transfers import pack
from tests.support.pack_manifest import pack_manifest_url, read_manifest
from tests.support.repo_client import InMemoryGofileRepoClient

MIB = 1024 * 1024


class _WarnPackClient(InMemoryGofileRepoClient):
    def __init__(self) -> None:
        super().__init__()
        self.warnings: list[str] = []


def test_parity_pack_raises_chunk_size_instead_of_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _WarnPackClient()
    src = tmp_path / "big.bin"
    src.write_bytes(os.urandom(5 * MIB + 123))
    monkeypatch.setattr(pack.manifest, "MAX_DATA_SHARDS", 2)
    monkeypatch.setattr(pack.upload, "MAX_DATA_SHARDS", 2)

    up = pack.pack_upload(client, src, folder_id="root1", chunk_size=MIB, parity_shards=1)
    assert up["ok"] is True
    assert up["part_count"] == 2
    assert up["chunk_size"] == 3 * MIB
    assert len(up["warnings"]) == 1
    assert "at most 2 data shards" in up["warnings"][0]
    assert client.warnings == up["warnings"]

    manifest = read_manifest(client, pack_manifest_url(client, str(up["pack_folder_id"])))
    assert manifest["chunk_size"] == 3 * MIB
    assert manifest["shard_unit"] == 3 * MIB
    assert [p["size"] for p in manifest["parts"]] == [3 * MIB, 2 * MIB + 123]

    # Exactly at the ceiling nothing is raised, and packs without parity are never touched.
    exact = tmp_path / "exact.bin"
    exact.write_bytes(os.urandom(2 * MIB))
    at_limit = pack.pack_upload(client, exact, folder_id="root1", chunk_size=MIB, parity_shards=1)
    assert at_limit["part_count"] == 2
    assert at_limit["chunk_size"] == MIB
    assert at_limit["warnings"] == []

    plain = pack.pack_upload(client, src, folder_id="root1", chunk_size=MIB, parity_shards=0)
    assert plain["part_count"] == 6
    assert plain["chunk_size"] == MIB
    assert plain["warnings"] == []
