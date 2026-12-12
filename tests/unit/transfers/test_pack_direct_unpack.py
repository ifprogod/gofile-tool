"""Pack direct unpack: Reed-Solomon healing, signing, guard clauses, and fallback download."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import pack, signing
from tests.support.pack_manifest import (
    drop_remote,
    pack_part_urls,
    upload_pack,
)
from tests.support.repo_client import DirectUnpackClient, InMemoryGofileRepoClient


def test_pack_reed_solomon_direct_unpack_signing_and_inspect(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["pack-parent"] = {
        "id": "pack-parent",
        "name": "pack-parent",
        "type": "folder",
        "children": {},
    }
    src_file = tmp_path / "dataset.bin"
    payload = os.urandom(2 * 1024 * 1024 + 3333)
    src_file.write_bytes(payload)
    sign_kp = signing.generate_ed25519_keypair()

    up = pack.pack_upload(
        client,
        src_file,
        folder_id="pack-parent",
        chunk_size=1024 * 1024,
        workers=3,
        parity_shards=2,
        sign_private_key=sign_kp["private_key"],
    )
    assert up["parity_shards"] == 2 and up["signed"] is True and up["merkle_sha256"]
    pack_code = up["pack_folder_id"]

    # Inspect remote manifest + signature without downloading parts
    inspected = pack.pack_inspect(client, pack_code, verify_pubkey=sign_kp["public_key"])
    assert inspected["parity_shards"] == 2 and inspected["signature_verified"] is True

    # Delete one data part from the remote folder -> direct_unpack heals via Reed-Solomon.
    pchildren = client.folders[pack_code]["children"]
    part0_id = next(k for k, v in pchildren.items() if v["name"].endswith(".part.000000"))
    del pchildren[part0_id]

    out_dir = tmp_path / "unpacked"
    dl = pack.pack_download(
        client,
        pack_code,
        out_dir,
        workers=2,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
    )
    assert dl["ok"] is True and dl["recovered_shards"] == 1
    assert (out_dir / "dataset.bin").read_bytes() == payload


def test_pack_direct_unpack_guard_clauses(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.folders["empty"] = {"id": "empty", "name": "empty", "type": "folder", "children": {}}
    with pytest.raises(GofileError, match="exactly one"):
        pack.pack_download(client, "empty", tmp_path / "o1", direct_unpack=True)

    src, code, _manifest_url = upload_pack(client, tmp_path, parity_shards=0)
    out = tmp_path / "guard"
    out.mkdir()
    (out / "data.bin").write_bytes(b"occupied")
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)

    client.token = ""
    ok = pack.pack_download(client, code, tmp_path / "guard2", direct_unpack=True)
    assert ok["ok"] is True and client.token == "tok-fresh"


def test_pack_direct_unpack_heals_with_parity_and_progress(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    src, code, manifest_url = upload_pack(client, tmp_path, parity_shards=2)
    parts = pack_part_urls(client, code)
    data_url = next(url for name, url in parts.items() if ".part.000000" in name)
    parity_url = next(url for name, url in parts.items() if ".parity." in name)

    # A missing data shard is healed through the Reed-Solomon parity block.
    drop_remote(client, code, ".part.000000")
    out = tmp_path / "healed"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        workers=2,
        direct_unpack=True,
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["recovered_shards"] == 1 and res["zero_temp_disk"] is True
    assert (out / "data.bin").read_bytes() == src.read_bytes()
    assert progress

    # A missing parity block is tolerated while another parity block still heals the data.
    client2 = DirectUnpackClient()
    src2, code2, _m2 = upload_pack(client2, tmp_path, name="h2.bin", parity_shards=2)
    drop_remote(client2, code2, ".part.000000")
    drop_remote(client2, code2, ".parity.000001")
    res2 = pack.pack_download(client2, code2, tmp_path / "healed2", workers=2, direct_unpack=True)
    assert res2["recovered_shards"] == 1
    assert (tmp_path / "healed2" / "h2.bin").read_bytes() == src2.read_bytes()
    assert data_url and parity_url


def test_pack_direct_unpack_worker_early_exit(tmp_path: Path) -> None:
    """A fatal worker error stops the remaining parts of the same pack."""
    client = DirectUnpackClient()
    _src, code, _m = upload_pack(client, tmp_path, name="w.bin", parity_shards=0)
    urls = pack_part_urls(client, code)
    first_url = next(url for name, url in urls.items() if ".part.000000" in name)

    def _raise_fatal(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == first_url:
            raise RuntimeError("fatal-first")
        return None

    client.get_hook = _raise_fatal
    with pytest.raises(RuntimeError):
        pack.pack_download(client, code, tmp_path / "wout", workers=1, direct_unpack=True)


def test_pack_fallback_download_path(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    sign_kp = signing.generate_ed25519_keypair()
    src, code, _m = upload_pack(
        client, tmp_path, name="fb.bin", parity_shards=0, sign_private_key=sign_kp["private_key"]
    )
    out = tmp_path / "fb"
    progress: list[tuple[int, int]] = []
    res = pack.pack_download(
        client,
        code,
        out,
        direct_unpack=True,
        verify_pubkey=sign_kp["public_key"],
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert res["ok"] is True and res["zero_temp_disk"] is False
    assert (out / "fb.bin").read_bytes() == src.read_bytes()
    assert progress
    with pytest.raises(GofileError, match="already exists"):
        pack.pack_download(client, code, out, direct_unpack=True)
