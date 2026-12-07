"""N-11 audit round: encrypted repository metadata is never exposed without its key."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import v030_handlers
from gofile_tool.errors import GofileError
from gofile_tool.transfers import repo
from gofile_tool.transfers.crypto import MAGIC
from tests.unit.transfers.test_transfer_engines import InMemoryGofileRepoClient

PASSPHRASE = "repo-secret"
CHUNKS = {"min_chunk": 1024, "avg_chunk": 2048, "max_chunk": 4096}


def _folder_named(client: Any, root: str, name: str) -> str:
    for key, entry in client.folders[root]["children"].items():
        if entry["name"] == name:
            return str(key)
    raise AssertionError(f"{name} folder missing")


def _snapshot_entries(client: Any, root: str) -> list[dict[str, Any]]:
    folder = _folder_named(client, root, repo.SNAPSHOTS_DIR_NAME)
    return list(client.folders[folder]["children"].values())


def _encrypted_repo(tmp_path: Path) -> tuple[Any, Path, dict[str, Any]]:
    client = InMemoryGofileRepoClient()
    client.folders["enc"] = {"id": "enc", "name": "enc", "type": "folder", "children": {}}
    repo.repo_init(client, "enc", encrypted=True)
    source = tmp_path / "src"
    (source / "sub").mkdir(parents=True)
    (source / "sub" / "secret.txt").write_bytes(b"top secret payload\n" * 500)
    backup = repo.repo_backup(client, source, "enc", tag="nightly", passphrase=PASSPHRASE, **CHUNKS)
    return client, source, backup


def test_encrypted_snapshot_metadata_is_ciphertext_on_the_server(tmp_path: Path) -> None:
    client, _, _ = _encrypted_repo(tmp_path)
    entries = _snapshot_entries(client, "enc")
    assert len(entries) == 1
    raw = client.http_blobs[str(entries[0]["link"])]
    assert raw.startswith(MAGIC)
    # Neither file names nor the tag are readable without the key.
    assert b"secret.txt" not in raw and b"nightly" not in raw


def test_snapshots_and_check_require_the_key(tmp_path: Path) -> None:
    client, source, backup = _encrypted_repo(tmp_path)
    for call in (
        lambda: repo.repo_snapshots(client, "enc"),
        lambda: repo.repo_check(client, "enc"),
        lambda: repo.repo_check(client, "enc", prune=True),
    ):
        with pytest.raises(GofileError) as caught:
            call()
        assert caught.value.code == "AUTH_REQUIRED"

    listed = repo.repo_snapshots(client, "enc", passphrase=PASSPHRASE)
    assert listed["encrypted"] is True and listed["count"] == 1
    assert listed["snapshots"][0]["snapshot_id"] == backup["snapshot_id"]
    assert listed["snapshots"][0]["tag"] == "nightly"
    assert listed["snapshots"][0]["file_count"] == 1

    checked = repo.repo_check(client, "enc", passphrase=PASSPHRASE)
    assert checked["ok"] is True and checked["snapshots_checked"] == 1
    assert checked["orphan_chunks"] == 0

    with pytest.raises(GofileError) as wrong:
        repo.repo_snapshots(client, "enc", passphrase="wrong")
    assert wrong.value.code == "INTEGRITY_ERROR"

    restored = repo.repo_restore(
        client, "enc", backup["snapshot_id"], tmp_path / "out", passphrase=PASSPHRASE
    )
    assert restored["restored_files"] == 1
    restored_file = tmp_path / "out" / "sub" / "secret.txt"
    assert restored_file.read_bytes() == (source / "sub" / "secret.txt").read_bytes()


def test_legacy_plaintext_snapshot_in_encrypted_repo_still_reads(tmp_path: Path) -> None:
    client, _, _ = _encrypted_repo(tmp_path)
    entry = _snapshot_entries(client, "enc")[0]
    link = str(entry["link"])
    document = repo._decode_snapshot_doc(client.http_blobs[link], PASSPHRASE)
    client.http_blobs[link] = json.dumps(document).encode("utf-8")

    # Without the key the repository stays closed even for legacy documents.
    with pytest.raises(GofileError) as caught:
        repo.repo_snapshots(client, "enc")
    assert caught.value.code == "AUTH_REQUIRED"
    listed = repo.repo_snapshots(client, "enc", passphrase=PASSPHRASE)
    assert listed["snapshots"][0]["tag"] == "nightly"
    assert repo.repo_check(client, "enc", passphrase=PASSPHRASE)["ok"] is True


def test_plain_repository_is_unchanged(tmp_path: Path) -> None:
    client = InMemoryGofileRepoClient()
    repo.repo_init(client, "root1", encrypted=False)
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.bin").write_bytes(b"A" * 5000)
    backup = repo.repo_backup(client, source, "root1", **CHUNKS)
    raw = client.http_blobs[str(_snapshot_entries(client, "root1")[0]["link"])]
    assert raw.startswith(b"{") and b"a.bin" in raw
    assert repo.repo_snapshots(client, "root1")["count"] == 1
    assert repo.repo_check(client, "root1")["ok"] is True
    assert repo.repo_restore(client, "root1", backup["snapshot_id"], tmp_path / "out")
    assert (tmp_path / "out" / "a.bin").read_bytes() == b"A" * 5000


def test_snapshot_document_must_be_an_object() -> None:
    encoded = repo._encode_snapshot_doc({"snapshot_version": 1}, None)
    assert json.loads(encoded.decode("utf-8")) == {"snapshot_version": 1}
    with pytest.raises(GofileError) as caught:
        repo._decode_snapshot_doc(b"[]", None)
    assert caught.value.code == "SCHEMA_ERROR"


def test_cli_forwards_key_env_to_snapshots_and_check(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, dict[str, Any]] = {}

    def fake_snapshots(client: Any, folder_id: str, **kw: Any) -> dict[str, Any]:
        seen["snapshots"] = kw
        return {"ok": True}

    def fake_check(client: Any, folder_id: str, **kw: Any) -> dict[str, Any]:
        seen["check"] = kw
        return {"ok": True}

    monkeypatch.setattr("gofile_tool.transfers.repo.repo_snapshots", fake_snapshots)
    monkeypatch.setattr("gofile_tool.transfers.repo.repo_check", fake_check)
    monkeypatch.setenv("GFT_N11_KEY", PASSPHRASE)
    base = dict(
        folder_id="f",
        target=None,
        key_env="GFT_N11_KEY",
        sign_key_env=None,
        workers=1,
        yes=True,
        prune=False,
    )
    assert v030_handlers.run_repo_command(
        object(), Namespace(repo_action="snapshots", **base), {}
    ) == {"ok": True}
    assert v030_handlers.run_repo_command(object(), Namespace(repo_action="check", **base), {}) == {
        "ok": True
    }
    assert seen == {
        "snapshots": {"passphrase": PASSPHRASE},
        "check": {"prune": False, "passphrase": PASSPHRASE},
    }


def test_encrypted_snapshot_in_plain_repository_requires_the_key(tmp_path: Path) -> None:
    client, _, _ = _encrypted_repo(tmp_path)
    entry = _snapshot_entries(client, "enc")[0]
    raw = client.http_blobs[str(entry["link"])]

    # A document that is encrypted on its own still never leaks without the key,
    # even when the repository config claims to be plaintext.
    plain = InMemoryGofileRepoClient()
    repo.repo_init(plain, "root1", encrypted=False)
    document = tmp_path / str(entry["name"])
    document.write_bytes(raw)
    plain.upload(document, folder_id=_folder_named(plain, "root1", repo.SNAPSHOTS_DIR_NAME))

    with pytest.raises(GofileError) as caught:
        repo.repo_snapshots(plain, "root1")
    assert caught.value.code == "AUTH_REQUIRED"
    assert "Encrypted snapshot metadata" in str(caught.value)
    listed = repo.repo_snapshots(plain, "root1", passphrase=PASSPHRASE)
    assert listed["snapshots"][0]["tag"] == "nightly"
