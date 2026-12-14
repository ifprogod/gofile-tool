"""Storage-plugin backup jobs, retention, and restore drills."""

from __future__ import annotations

import re
import types
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs import backup_spec
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _archive_extension,
    _archive_name,
    _close_storage,
    _is_storage_backup,
    _open_storage,
    _prune_gofile,
    _prune_storage,
    _run_storage_backup,
    _storage_backup_keys,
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


class _ClosingStorage(LocalStorage):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def test_storage_backup_keys_are_strictly_this_jobs_archives() -> None:
    job = BackupJob("nightly", Path("."), "folder")
    assert _is_storage_backup(job, "nightly/20260101T000000Z.tar.gz") is True
    assert _is_storage_backup(job, "nightly/20260101T000000Z-2.tar.gz") is True
    for foreign in (
        "nightly",
        "nightly/notes.txt",
        "nightly/20260101T000000Z.tar.gz.gftidx.json",
        "nightly/20260101T000000Z.zip",
        "nightly2/20260101T000000Z.tar.gz",
        "other/nightly/20260101T000000Z.tar.gz",
        "nightly/sub/20260101T000000Z.tar.gz",
        "nightly/2026.tar.gz",
    ):
        assert _is_storage_backup(job, foreign) is False
    assert _storage_backup_keys(job, ["nightly", "nightly/20260101T000000Z.tar.gz"]) == [
        "nightly/20260101T000000Z.tar.gz"
    ]


def test_storage_backup_and_drill_prune_only_archives_and_close_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One stamp for every run keeps the collision counter deterministic across a second boundary.
    monkeypatch.setattr(
        backup_spec.naming.time, "gmtime", lambda secs=None: (2026, 1, 1, 0, 0, 0, 0, 1, 0)
    )
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_bytes(b"alpha")
    store = tmp_path / "store"
    storage = _ClosingStorage(store)
    monkeypatch.setattr(backup_spec.drill, "_open_storage", lambda job: storage)
    monkeypatch.setattr(backup_spec.storage, "_open_storage", lambda job: storage)
    options = {"root": str(store)}
    keep_all = BackupJob("nightly", source, "folder", storage="local", storage_options=options)
    keys = [_run_storage_backup(keep_all)["key"] for _ in range(3)]
    assert keys[0].endswith(".tar.gz") and keys[1].endswith("-1.tar.gz")
    assert keys[2].endswith("-2.tar.gz")
    assert sorted(item.name for item in (store / "nightly").iterdir()) == sorted(
        key.split("/")[-1] for key in keys
    )
    assert storage.closed == 3

    # Unrelated objects under the prefix and a sibling job are never pruned.
    (store / "nightly" / "notes.txt").write_bytes(b"keep")
    (store / "nightly2").mkdir()
    (store / "nightly2" / "20260101T000000Z.tar.gz").write_bytes(b"keep")
    job = BackupJob(
        "nightly", source, "folder", retention=1, storage="local", storage_options=options
    )
    keys.append(_run_storage_backup(job)["key"])
    assert keys[3].endswith("-3.tar.gz")
    # Retention kept only the newest archive.
    assert sorted(item.name for item in (store / "nightly").iterdir()) == sorted(
        ["notes.txt", keys[3].split("/")[-1]]
    )
    assert (store / "nightly" / "notes.txt").is_file()
    assert (store / "nightly2" / "20260101T000000Z.tar.gz").is_file()
    assert storage.closed == 4

    drill = run_restore_drill(object(), job, tmp_path / "drill")
    assert drill["ok"] is True and drill["restored_files"] == 1
    assert drill["restore"]["key"] == keys[3]
    assert storage.closed == 5

    class _NoClose:
        pass

    _close_storage(_NoClose())
    _close_storage(storage)
    assert storage.closed == 6


def test_open_storage_rejects_unknown_plugin_options(tmp_path: Path) -> None:
    cases = [
        ("s3", {"bucket": "b", "prefixh": "x"}),
        ("webdav", {"base_url": "https://example.test", "usernme": "u"}),
        ("sftp", {"host": "h", "username": "u", "portt": 22}),
    ]
    for storage, options in cases:
        with pytest.raises(GofileError) as caught:
            backup_spec._open_storage(
                BackupJob("j", tmp_path, "f", storage=storage, storage_options=options)
            )
        assert caught.value.code == "INVALID_INPUT"
        assert "Unknown" in str(caught.value)
    # Known options still reach the plugin.
    plugin = backup_spec._open_storage(
        BackupJob(
            "j",
            tmp_path,
            "f",
            storage="s3",
            storage_options={"bucket": "b", "prefix": "p", "client": types.SimpleNamespace()},
        )
    )
    assert plugin.bucket == "b" and plugin.prefix == "p"


def test_job_spec_cannot_inject_transport_objects(tmp_path: Path) -> None:
    base = {"name": "j", "source": str(tmp_path), "folder_id": "f", "storage": "s3"}
    for key in ("client", "session", "sftp_client"):
        with pytest.raises(GofileError) as caught:
            backup_spec.parse_job_spec(
                {**base, "storage_options": {"bucket": "b", key: {}}}, base_dir=tmp_path
            )
        assert caught.value.code == "INVALID_INPUT" and key in str(caught.value)
    job = backup_spec.parse_job_spec(
        {**base, "storage_options": {"bucket": "b"}}, base_dir=tmp_path
    )
    assert job.storage_options == {"bucket": "b"}
