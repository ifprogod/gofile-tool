"""Folder lifecycle audit, keepalive, and heal."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs import lifecycle
from tests.support.gateway import GatewayClient


def _lifecycle_client() -> GatewayClient:
    client = GatewayClient()
    client.folders["root1"]["children"]["dir1"] = {
        "id": "dir1",
        "name": "sub",
        "type": "folder",
    }
    client.folders["dir1"] = {"id": "dir1", "name": "sub", "type": "folder", "children": {}}
    now = int(time.time())
    entry = {
        "id": "file1",
        "name": "old.bin",
        "type": "file",
        "size": 12,
        "md5": "0" * 32,
        "link": "https://store1.gofile.io/download/file1/old.bin",
        "canAccess": True,
        "expiry": now + 10,
        "isFrozen": True,
    }
    client.files_by_id["file1"] = entry
    client.folders["dir1"]["children"]["file1"] = entry
    return client


def test_lifecycle_audit_reports_expiry_and_freeze(tmp_path: Path) -> None:
    client = _lifecycle_client()
    res = lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=3600)
    assert res["healthy"] is False
    assert res["scanned_items"] == 3
    assert any(n["type"] == "file" and n["frozen"] for n in res["frozen_files"])
    assert res["expiring_soon"]

    healthy = lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=0)
    assert healthy["expiring_soon"] == []

    with pytest.raises(GofileError, match="warn_within_seconds"):
        lifecycle.lifecycle_audit(client, "root1", warn_within_seconds=-1)
    with pytest.raises(GofileError, match="local_mirror"):
        lifecycle.lifecycle_audit(client, "root1", local_mirror=tmp_path / "missing")


def test_lifecycle_audit_missing_from_remote(tmp_path: Path) -> None:
    client = _lifecycle_client()
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "local-only.txt").write_bytes(b"local")
    res = lifecycle.lifecycle_audit(client, "root1", local_mirror=mirror)
    assert res["missing_from_remote"] == ["local-only.txt"]
    assert res["healthy"] is False


def test_lifecycle_keepalive_extends_folders(tmp_path: Path) -> None:
    client = _lifecycle_client()
    res = lifecycle.lifecycle_keepalive(client, "root1", extend_seconds=3600)
    assert res["ok"] is True and res["updated_count"] >= 1
    assert any(call[0] == "set" for call in client.manage_calls)

    client2 = _lifecycle_client()
    res2 = lifecycle.lifecycle_keepalive(
        client2, "root1", extend_seconds=3600, only_expiring_within=1
    )
    assert res2["updated_count"] == 0

    with pytest.raises(GofileError, match="extend_seconds"):
        lifecycle.lifecycle_keepalive(client, "root1", extend_seconds=10)


def test_lifecycle_heal_pushes_missing_files(tmp_path: Path) -> None:
    client = GatewayClient()
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "new.txt").write_bytes(b"heal me")
    res = lifecycle.lifecycle_heal(client, mirror, "root1")
    assert res["ok"] is True
    assert res["healed_files"] == 1
    assert res["intact_skipped"] == 0


def test_lifecycle_non_folder_and_odd_children(tmp_path: Path) -> None:
    client = GatewayClient()
    entry = {
        "id": "file1",
        "name": "plain.bin",
        "type": "file",
        "size": 1,
        "md5": "0" * 32,
        "link": "https://store1.gofile.io/download/file1/plain.bin",
        "canAccess": True,
    }
    client.files_by_id["file1"] = entry
    client.folders["root1"]["children"]["file1"] = entry
    with pytest.raises(GofileError, match="Lifecycle target must be a folder"):
        lifecycle.lifecycle_audit(client, "file1")

    # Children without a usable id, of an unknown type, or forming a cycle are skipped.
    client2 = GatewayClient()
    client2.folders["root1"]["children"] = {
        "x1": {"id": 42, "name": "bad-id", "type": "file"},
        "x2": {"id": "x2", "name": "weird", "type": "socket"},
        "x3": {"id": "root1", "name": "cycle", "type": "folder"},
    }
    res = lifecycle.lifecycle_audit(client2, "root1")
    assert res["scanned_items"] == 1


def test_lifecycle_keepalive_updates_expiring_folder(tmp_path: Path) -> None:
    client = GatewayClient()
    now = int(time.time())
    client.folders["root1"]["expiry"] = now + 10
    res = lifecycle.lifecycle_keepalive(
        client, "root1", extend_seconds=3600, only_expiring_within=3600
    )
    assert res["updated_count"] == 1
    assert client.folders["root1"]["expiry"] == res["new_expiry"]


def test_lifecycle_audit_matching_mirror_file(tmp_path: Path) -> None:
    client = GatewayClient()
    payload = b"shared"
    src = tmp_path / "shared.bin"
    src.write_bytes(payload)
    client.upload(src, folder_id="root1")
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    (mirror / "shared.bin").write_bytes(payload)
    res = lifecycle.lifecycle_audit(client, "root1", local_mirror=mirror)
    assert res["missing_from_remote"] == []
    assert res["healthy"] is True
