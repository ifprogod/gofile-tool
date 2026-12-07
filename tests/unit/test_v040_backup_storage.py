"""Storage-plugin backup jobs, retention, and restore drills."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _archive_extension,
    _archive_name,
    _open_storage,
    _prune_gofile,
    _prune_storage,
    _versioned_key,
    run_backup_job,
    run_restore_drill,
)
from gofile_tool.storage.local import LocalStorage


def test_archive_names() -> None:
    base = BackupJob("nightly", Path("."), "folder")
    assert _archive_extension("gz") == ".tar.gz"
    assert _archive_extension("zst") == ".tar.zst"
    assert _archive_extension("xz") == ".tar.xz"
    assert _archive_extension("none") == ".tar"
    assert _archive_name(base) == "nightly.tar.gz"
    assert (
        _archive_name(BackupJob("nightly.tar.zst", Path("."), "f", compression="zst"))
        == "nightly.tar.zst"
    )


def test_open_storage_variants(tmp_path: Path) -> None:
    local = _open_storage(
        BackupJob(
            "j", tmp_path, "f", storage="local", storage_options={"root": str(tmp_path / "store")}
        )
    )
    assert isinstance(local, LocalStorage)
    with pytest.raises(GofileError):
        _open_storage(BackupJob("j", tmp_path, "f", storage="local"))
    with pytest.raises(GofileError):
        _open_storage(
            BackupJob(
                "j",
                tmp_path,
                "f",
                storage="local",
                storage_options={"root": str(tmp_path), "unknown": 1},
            )
        )
    with pytest.raises(GofileError):
        _open_storage(BackupJob("j", tmp_path, "f", storage="s3"))
    with pytest.raises(GofileError):
        _open_storage(BackupJob("j", tmp_path, "f", storage="webdav"))
    with pytest.raises(GofileError):
        _open_storage(BackupJob("j", tmp_path, "f", storage="sftp"))
    with pytest.raises(GofileError):
        _open_storage(BackupJob("j", tmp_path, "f", storage="unknown"))

    class S3Client:
        pass

    assert (
        _open_storage(
            BackupJob(
                "j",
                tmp_path,
                "f",
                storage="s3",
                storage_options={"bucket": "b", "client": S3Client()},
            )
        ).bucket
        == "b"
    )

    class Session:
        pass

    assert (
        _open_storage(
            BackupJob(
                "j",
                tmp_path,
                "f",
                storage="webdav",
                storage_options={"base_url": "https://example.test", "session": Session()},
            )
        ).base_url
        == "https://example.test"
    )

    class SFTP:
        pass

    assert (
        _open_storage(
            BackupJob(
                "j",
                tmp_path,
                "f",
                storage="sftp",
                storage_options={"host": "h", "username": "u", "sftp_client": SFTP()},
            )
        ).host
        == "h"
    )


def test_versioned_key_and_storage_pruning(tmp_path: Path) -> None:
    class Storage:
        def __init__(self) -> None:
            self.keys = {"j/stamp"}
            self.deleted: list[str] = []

        def exists(self, key: str) -> bool:
            return key in self.keys

        def list(self, prefix: str) -> list[str]:
            # Foreign objects and a sibling job share the listing; neither is prunable.
            return [
                "j/20260101T000000Z.tar.gz",
                "j/20260102T000000Z.tar.gz",
                "j/20260102T000000Z-1.tar.gz",
                "j/20260103T000000Z.tar.gz",
                "j/notes.txt",
                "j2/20260101T000000Z.tar.gz",
            ]

        def delete(self, key: str) -> None:
            self.deleted.append(key)

    storage = Storage()
    job = BackupJob("j", tmp_path, "f", retention=0)
    assert _versioned_key(storage, job).startswith("j/")
    assert _prune_storage(storage, job) == []
    job = BackupJob("j", tmp_path, "f", retention=2)
    assert _prune_storage(storage, job) == [
        "j/20260101T000000Z.tar.gz",
        "j/20260102T000000Z.tar.gz",
    ]
    assert storage.deleted == ["j/20260101T000000Z.tar.gz", "j/20260102T000000Z.tar.gz"]


def test_gofile_retention() -> None:
    class Client:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [
                {"id": "a1", "name": "nightly.tar", "createTime": 1},
                {"id": "i1", "name": "nightly.tar.gftidx.json", "createTime": 1},
                {"id": "a2", "name": "nightly.tar", "createTime": 2},
                {"id": "i2", "name": "nightly.tar.gftidx.json", "createTime": 2},
                {"id": "a3", "name": "nightly.tar", "createTime": 3},
                {"id": "i3", "name": "nightly.tar.gftidx.json", "createTime": 3},
                {"id": "other", "name": "unrelated", "createTime": 0},
                {"id": "", "name": "nightly.tar", "createTime": 4},
            ]

        def delete(self, ids: list[str]) -> None:
            self.deleted.extend(ids)

    client = Client()
    job = BackupJob("nightly", Path("."), "folder", compression="none", retention=2)
    pruned = _prune_gofile(client, job)
    assert set(pruned) == {"a1", "i1"}
    assert set(client.deleted) == {"a1", "i1"}
    assert _prune_gofile(client, BackupJob("nightly", Path("."), "f", retention=0)) == []
    gz_job = BackupJob("nightly", Path("."), "folder", compression="gz", retention=1)

    class GzClient(Client):
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [
                {"id": "g1", "name": "nightly.tar.gz", "createTime": 1},
                {"id": "g2", "name": "nightly.tar.gz", "createTime": 2},
            ]

    gz_client = GzClient()
    assert set(_prune_gofile(gz_client, gz_job)) == {"g1"}

    class NoRetention:
        pass

    with pytest.raises(GofileError):
        _prune_gofile(NoRetention(), job)


def test_local_storage_backup_and_restore_drill(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("alpha")
    (source / "sub").mkdir()
    (source / "sub" / "b.txt").write_text("beta")
    job = BackupJob(
        "nightly",
        source,
        "folder",
        compression="gz",
        retention=1,
        storage="local",
        storage_options={"root": str(tmp_path / "store")},
    )
    first = run_backup_job(object(), job)
    assert first["ok"] and first["pruned"] == []
    second = run_backup_job(object(), job)
    assert second["ok"] and len(second["pruned"]) == 1
    drill = run_restore_drill(object(), job, tmp_path / "drill")
    assert drill["ok"] and drill["restored_files"] == 2
    empty = BackupJob(
        "empty",
        source,
        "folder",
        storage="local",
        storage_options={"root": str(tmp_path / "empty-store")},
    )
    with pytest.raises(GofileError):
        run_restore_drill(object(), empty, tmp_path / "empty-drill")


def test_gofile_backup_passes_archive_name_and_prunes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    import gofile_tool.transfers.archive as archive

    def fake_upload(client: Any, source: Path, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"ok": True}

    class Client:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return []

        def delete(self, ids: list[str]) -> None:
            raise AssertionError("nothing to delete")

    monkeypatch.setattr(archive, "archive_upload", fake_upload)
    source = Path(".")
    job = BackupJob("nightly", source, "folder", compression="none", retention=1)
    result = run_backup_job(Client(), job)
    # Backups are timestamped so repeated runs never collide on one name.
    assert result["ok"] and re.fullmatch(r"nightly-\d{8}T\d{6}Z\.tar", calls[0]["archive_name"])
    assert result["archive_name"] == calls[0]["archive_name"]
    assert calls[0]["with_index"] is True
