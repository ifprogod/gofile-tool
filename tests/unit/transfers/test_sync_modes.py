"""Sync modes: incremental push/pull, mirror, and bidirectional."""

import hashlib
from pathlib import Path
from typing import Any

from gofile_tool import Gofile


def test_sync_push_and_pull_incremental_diff(tmp_path: Path) -> None:
    local = tmp_path / "local_sync"
    local.mkdir()
    (local / "same.txt").write_bytes(b"unchanged")
    (local / "new.txt").write_bytes(b"fresh")
    same_md5 = hashlib.md5(b"unchanged", usedforsecurity=False).hexdigest()

    client = Gofile(token="owner-tok", auth_mode="api")
    uploaded_names: list[str] = []

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        return {
            "status": "ok",
            "data": {
                "id": "remoteRoot",
                "type": "folder",
                "children": {
                    "f1": {
                        "id": "f1",
                        "type": "file",
                        "name": "same.txt",
                        "size": 9,
                        "md5": same_md5,
                    }
                },
            },
            "metadata": {"hasNextPage": False},
        }

    def fake_upload(p: Path, **kw: Any) -> dict[str, Any]:
        uploaded_names.append(Path(p).name)
        return {"ok": True, "file_id": "new_id"}

    client.info = fake_info  # type: ignore[method-assign]
    client.upload = fake_upload  # type: ignore[method-assign]

    dry = client.sync_push(local, "remoteRoot", dry_run=True)
    assert dry["skipped"] == 1 and dry["planned_uploads"] == ["new.txt"]
    assert uploaded_names == []

    push = client.sync_push(local, "remoteRoot")
    assert push["skipped"] == 1 and push["uploaded"] == 1
    assert uploaded_names == ["new.txt"]

    # Sync pull skips matching local file and downloads only missing one
    pull_dir = tmp_path / "pull_sync"
    pull_dir.mkdir()
    (pull_dir / "same.txt").write_bytes(b"unchanged")
    new_md5 = hashlib.md5(b"fresh", usedforsecurity=False).hexdigest()
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {"id": "f1", "name": "same.txt", "size": 9, "md5": same_md5, "_parts": []},
        {"id": "f2", "name": "new.txt", "size": 5, "md5": new_md5, "_parts": []},
    ]

    def fake_get_one(f: dict[str, Any], out: Path, *a: Any, **kw: Any) -> dict[str, Any]:
        dst = Path(out) / f["name"]
        dst.write_bytes(b"fresh")
        return {"file": f["name"], "path": str(dst), "ok": True}

    client._get_one = fake_get_one  # type: ignore[method-assign]
    pull = client.sync_pull("remoteRoot", pull_dir)
    assert pull["skipped"] == 1 and pull["downloaded"] == 1
    assert (pull_dir / "new.txt").read_bytes() == b"fresh"


def test_sync_mirror_and_bidirectional(tmp_path: Path) -> None:
    local = tmp_path / "sync_dir"
    local.mkdir()
    (local / "keep.txt").write_bytes(b"keep-bytes")
    keep_md5 = hashlib.md5(b"keep-bytes", usedforsecurity=False).hexdigest()
    remote_blob = b"from-remote"
    remote_md5 = hashlib.md5(remote_blob, usedforsecurity=False).hexdigest()

    deleted_batches: list[str] = []
    uploaded_files: list[str] = []

    client = Gofile(token="owner-tok", auth_mode="api")
    client.info = lambda code, **kw: {  # type: ignore[method-assign]
        "status": "ok",
        "data": {
            "id": "folderA",
            "type": "folder",
            "children": {
                "k1": {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "type": "file",
                    "name": "keep.txt",
                    "size": len(b"keep-bytes"),
                    "md5": keep_md5,
                },
                "o1": {
                    "id": "22222222-2222-2222-2222-222222222222",
                    "type": "file",
                    "name": "orphan.txt",
                    "size": len(remote_blob),
                    "md5": remote_md5,
                },
            },
        },
        "metadata": {"hasNextPage": False},
    }
    client.delete = lambda *ids: (  # type: ignore[method-assign]
        deleted_batches.extend(ids[0] if ids and isinstance(ids[0], list) else ids)
        or {"status": "ok", "data": {}}
    )
    client.upload = lambda path, **kw: (  # type: ignore[method-assign]
        uploaded_files.append(Path(path).name) or {"ok": True, "file_id": "up1"}
    )

    # Mirror push deletes orphan.txt
    m_res = client.sync_push(local, "folderA", mirror=True)
    assert m_res["skipped"] == 1 and m_res["deleted_remote"] == 1
    assert deleted_batches == ["22222222-2222-2222-2222-222222222222"]

    # Bidirectional pulls orphan.txt to local and pushes new local_only.txt to remote.
    (local / "local_only.txt").write_bytes(b"new-local")
    client.walk = lambda code, **kw: [  # type: ignore[method-assign]
        {
            "id": "k1",
            "name": "keep.txt",
            "size": len(b"keep-bytes"),
            "md5": keep_md5,
            "_parts": [],
        },
        {
            "id": "o1",
            "name": "orphan.txt",
            "size": len(remote_blob),
            "md5": remote_md5,
            "_parts": [],
        },
    ]

    def fake_get_one(f: dict[str, Any], out_root: Path, verify: bool, **kw: Any) -> dict[str, Any]:
        dst = out_root / f["name"]
        dst.write_bytes(remote_blob)
        return {"ok": True, "file": f["name"], "path": str(dst)}

    client._get_one = fake_get_one  # type: ignore[method-assign]
    bi = client.sync_bidirectional(local, "folderA", workers=2)
    assert bi["downloaded"] == 1 and bi["uploaded"] == 1
    assert (local / "orphan.txt").read_bytes() == remote_blob
    assert uploaded_files == ["local_only.txt"]
    client.close()


def test_sync_bidirectional_accepts_a_missing_local_dir(tmp_path, monkeypatch, fake_service):
    """A byte cap must not reject the run before sync creates the directory.

    `sync_bidirectional` supports an absent local root (`mkdir`); the preflight
    used to call `plan_upload` on it first and fail the whole command.
    """
    from gofile_tool.cli.engine import run as engine_run

    config = tmp_path / "xdg" / "gofile-tool"
    config.mkdir(parents=True, exist_ok=True)
    (config / "gft.policy.toml").write_text("max_bytes_per_run = 10\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("GFT_POLICY_BYPASS", raising=False)

    import gofile_tool.transfers.sync as sync_mod

    seen: dict[str, str] = {}

    def _fake_bidirectional(client, local_dir, folder_id, **kwargs):
        seen["dir"] = str(local_dir)
        return {"direction": "bidirectional", "dry_run": bool(kwargs.get("dry_run"))}

    monkeypatch.setattr(sync_mod, "sync_bidirectional", _fake_bidirectional)
    missing = tmp_path / "not-created-yet"
    assert not missing.exists()
    envelope, code, _ = engine_run(
        ["sync", str(missing), "--bidirectional", "--folder-id", "FLD1", "--json"]
    )
    assert code == 0, envelope
    assert seen["dir"] == str(missing)
