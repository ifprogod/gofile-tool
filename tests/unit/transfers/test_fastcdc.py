"""FastCDC chunking: deterministic cut windows and a chunk-and-upload roundtrip."""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import repo, signing
from tests.support.repo_client import InMemoryGofileRepoClient


def test_fastcdc_cut_windows_are_deterministic() -> None:
    # A remainder between min and avg is emitted whole, without the avg..max scan.
    tail = b"\x00" * 1500
    assert list(
        repo.fastcdc_chunks(io.BytesIO(tail), min_size=1024, avg_size=2048, max_size=4096)
    ) == [tail]

    # A crafted window satisfies the small mask inside min..avg. Fixed bytes keep the
    # branch covered; the random payloads elsewhere in this file must not be relied on.
    needle = hashlib.sha256(b"gft-fastcdc-needle-21").digest() * 2
    data = b"\x00" * 1024 + needle + b"\x00" * 6000
    sizes = [
        len(c)
        for c in repo.fastcdc_chunks(io.BytesIO(data), min_size=1024, avg_size=2048, max_size=4096)
    ]
    assert sizes == [1054, 4096, 1938]


def test_fastcdc_and_repo_end_to_end(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="Invalid FastCDC bounds"):
        list(repo.fastcdc_chunks(io.BytesIO(b"x"), min_size=512, avg_size=1024, max_size=2048))
    assert list(repo.fastcdc_chunks(io.BytesIO(b""))) == []
    assert list(
        repo.fastcdc_chunks(io.BytesIO(b"tiny"), min_size=1024, avg_size=2048, max_size=4096)
    ) == [b"tiny"]

    # Multi-chunk stream hitting min..avg and avg..max Gear cut windows
    big_data = hashlib.sha512(b"seed").digest() * 2000  # ~128 KiB
    chunks = list(
        repo.fastcdc_chunks(io.BytesIO(big_data), min_size=1024, avg_size=4096, max_size=8192)
    )
    assert len(chunks) > 4 and b"".join(chunks) == big_data

    client = InMemoryGofileRepoClient()
    # Uninitialized check
    with pytest.raises(GofileError, match="not an initialized gft repository"):
        repo.repo_snapshots(client, "root1")

    # Plain repo init + idempotent re-init
    init1 = repo.repo_init(client, "root1", encrypted=False)
    assert init1["already_initialized"] is False
    init2 = repo.repo_init(client, "root1", encrypted=False)
    assert init2["already_initialized"] is True

    # Create source tree with executable + subdir + duplicate content
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    f_exec = src / "run.sh"
    f_exec.write_bytes(b"#!/bin/sh\necho hi\n" * 400)
    os.chmod(f_exec, 0o755)
    (src / "sub" / "copy.txt").write_bytes(f_exec.read_bytes())
    (src / "other.bin").write_bytes(os.urandom(20_000))

    # Reject passphrase on unencrypted repo & bad workers / source
    with pytest.raises(GofileError, match="unencrypted repository"):
        repo.repo_backup(client, src, "root1", passphrase="secret")
    with pytest.raises(GofileError, match="workers must be"):
        repo.repo_backup(client, src, "root1", workers=0)
    with pytest.raises(GofileError, match="existing directory"):
        repo.repo_backup(client, tmp_path / "nope", "root1")

    sign_kp = signing.generate_ed25519_keypair()
    b1 = repo.repo_backup(
        client,
        src,
        "root1",
        tag="v1",
        sign_private_key=sign_kp["private_key"],
        min_chunk=1024,
        avg_chunk=2048,
        max_chunk=4096,
    )
    assert b1["ok"] is True and b1["signed"] is True and b1["deduped_chunks"] >= 1

    # Second backup deduplicates 100% of unchanged chunks
    b2 = repo.repo_backup(
        client, src, "root1", tag="v2", min_chunk=1024, avg_chunk=2048, max_chunk=4096
    )
    assert b2["uploaded_chunks"] == 0 and b2["deduped_chunks"] >= 2

    snaps = repo.repo_snapshots(client, "root1")
    assert snaps["count"] == 2

    # Restore specific signed snapshot + collision check + latest restore
    out1 = tmp_path / "restored1"
    r1 = repo.repo_restore(
        client,
        "root1",
        b1["snapshot_id"],
        out1,
        verify_pubkey=sign_kp["public_key"],
    )
    assert r1["restored_files"] == 3
    assert (out1 / "sub" / "copy.txt").read_bytes() == f_exec.read_bytes()
    with pytest.raises(GofileError, match="already exists"):
        repo.repo_restore(client, "root1", "latest", out1)
    with pytest.raises(GofileError, match="Snapshot not found"):
        repo.repo_restore(client, "root1", "nonexistent", tmp_path / "r_none")
    with pytest.raises(GofileError, match="workers must be"):
        repo.repo_restore(client, "root1", "latest", tmp_path / "r_w", workers=0)

    # Inject an orphan chunk, run repo_check with prune=False then prune=True
    obj_fid = init1["objects_folder_id"]
    orphan_path = tmp_path / ("f" * 64 + ".blk")
    orphan_path.write_bytes(b"orphan")
    client.upload(orphan_path, folder_id=obj_fid)
    chk1 = repo.repo_check(client, "root1", prune=False)
    assert chk1["orphan_chunks"] == 1 and chk1["pruned_chunks"] == 0
    chk2 = repo.repo_check(client, "root1", prune=True)
    assert chk2["pruned_chunks"] == 1

    # Encrypted repo round-trip
    client.folders["enc-root"] = {"id": "enc-root", "name": "enc", "type": "folder", "children": {}}
    repo.repo_init(client, "enc-root", encrypted=True)
    with pytest.raises(GofileError, match="requires passphrase"):
        repo.repo_backup(client, src, "enc-root")
    eb = repo.repo_backup(
        client,
        src,
        "enc-root",
        passphrase="repo-secret",
        min_chunk=1024,
        avg_chunk=2048,
        max_chunk=4096,
    )
    with pytest.raises(GofileError, match="requires passphrase"):
        repo.repo_restore(client, "enc-root", "latest", tmp_path / "er0")
    er = repo.repo_restore(
        client, "enc-root", eb["snapshot_id"], tmp_path / "er1", passphrase="repo-secret"
    )
    assert er["restored_files"] == 3
