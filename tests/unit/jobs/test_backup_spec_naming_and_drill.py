"""Regression tests for the backup naming/drill audit finding (U-06).

Backups are timestamped so repeated runs never collide, and the restore drill
downloads one exact object (the newest) instead of a whole folder by name.
"""

from __future__ import annotations

import io
import re
import tarfile
from pathlib import Path
from typing import Any

import pytest

import gofile_tool.jobs.backup_spec as backup_spec
import gofile_tool.transfers.archive as archive
from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _archive_name,
    _archive_suffix,
    _backup_candidates,
    _backup_groups,
    _classify_backup_name,
    _next_archive_name,
    _prune_gofile,
    _prune_storage,
    _recency,
    _stamp_rank,
    run_backup_job,
    run_restore_drill,
)


class FolderClient:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.deleted: list[str] = []

    def walk(self, folder_id: str) -> list[dict[str, Any]]:
        return list(self.items)

    def delete(self, ids: list[str]) -> None:
        self.deleted.extend(ids)


def _item(oid: str, name: str, created: int) -> dict[str, Any]:
    return {"id": oid, "name": name, "createTime": created}


def test_classify_backup_name_recognises_legacy_and_timestamped_names() -> None:
    job = BackupJob("nightly", Path("."), "f")
    assert _classify_backup_name(job, "nightly.tar.gz") == ("archive", "nightly.tar.gz", False)
    assert _classify_backup_name(job, "nightly.tar.gz.gftidx.json") == (
        "index",
        "nightly.tar.gz",
        False,
    )
    assert _classify_backup_name(job, "nightly-20260101T000000Z.tar.gz") == (
        "archive",
        "nightly-20260101T000000Z.tar.gz",
        True,
    )
    assert _classify_backup_name(job, "nightly-20260101T000000Z-2.tar.gz.gftidx.json") == (
        "index",
        "nightly-20260101T000000Z-2.tar.gz",
        True,
    )
    for other in (
        "nightly.tar.zst",
        "nightly-backup.tar.gz",
        "nightly-20260101T000000.tar.gz",
        "nightly-20260101T000000Z.tar.gz.part",
        "other-20260101T000000Z.tar.gz",
        "nightly-20260101T000000Z.tar",
        "",
    ):
        assert _classify_backup_name(job, other) is None
    # A job name that already carries the suffix keeps one suffix only.
    zst = BackupJob("nightly.tar.zst", Path("."), "f", compression="zst")
    assert _archive_name(zst) == "nightly.tar.zst"
    assert _classify_backup_name(zst, "nightly.tar.zst-20260101T000000Z.tar.zst") is None
    assert _classify_backup_name(zst, "nightly.tar-20260101T000000Z.tar.zst") is None
    assert _classify_backup_name(zst, "nightly-20260101T000000Z.tar.zst") == (
        "archive",
        "nightly-20260101T000000Z.tar.zst",
        True,
    )


def test_next_archive_name_is_unique_per_second() -> None:
    job = BackupJob("nightly", Path("."), "f")
    client = FolderClient([])
    first = _next_archive_name(client, job)
    assert re.fullmatch(r"nightly-\d{8}T\d{6}Z\.tar\.gz", first)
    # A second run inside the same second gets its own name instead of colliding.
    client.items.append(_item("a", first, 1))
    second = _next_archive_name(client, job)
    assert re.fullmatch(r"nightly-\d{8}T\d{6}Z-1\.tar\.gz", second)
    assert _classify_backup_name(job, second) == ("archive", second, True)
    # Without a listing client the timestamp alone is used.
    assert re.fullmatch(r"nightly-\d{8}T\d{6}Z\.tar\.gz", _next_archive_name(object(), job))
    # A job name that already ends with the suffix is not doubled.
    zst = BackupJob("nightly.tar.zst", Path("."), "f", compression="zst")
    assert re.fullmatch(r"nightly-\d{8}T\d{6}Z\.tar\.zst", _next_archive_name(object(), zst))


def test_backup_job_uploads_timestamped_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        archive, "archive_upload", lambda client, src, **kw: calls.append(kw) or {"ok": True}
    )
    source = tmp_path / "src"
    source.mkdir()
    (source / "a").write_text("a")
    job = BackupJob("nightly", source, "folder", compression="zst")
    result = run_backup_job(FolderClient([]), job)
    assert result["archive_name"] == calls[0]["archive_name"]
    assert re.fullmatch(r"nightly-\d{8}T\d{6}Z\.tar\.zst", result["archive_name"])


def test_drill_downloads_newest_of_repeated_legacy_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("alpha")
    job = BackupJob("nightly", source, "folder")
    # Three backups share one name, exactly the state that used to raise COLLISION.
    client = FolderClient(
        [
            _item("old", "nightly.tar.gz", 10),
            _item("new", "nightly.tar.gz", 30),
            _item("mid", "nightly.tar.gz", 20),
        ]
    )
    requested: list[str] = []

    def fake_download(client_: Any, code: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        requested.append(code)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "a.txt").write_text("alpha")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)
    drill = run_restore_drill(client, job, tmp_path / "drill")
    assert drill["ok"] and requested == ["new"]
    assert drill["restore"]["archive"] == {
        "id": "new",
        "name": "nightly.tar.gz",
        "createTime": 30,
    }


def test_drill_prefers_timestamped_backup_and_reports_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("alpha")
    job = BackupJob("nightly", source, "folder", compression="none")
    client = FolderClient(
        [
            _item("legacy", "nightly.tar", 50),
            _item("v1", "nightly-20260101T000000Z.tar", 10),
            _item("v1i", "nightly-20260101T000000Z.tar.gftidx.json", 10),
            _item("v2", "nightly-20260102T000000Z.tar", 20),
            _item("v2i", "nightly-20260102T000000Z.tar.gftidx.json", 21),
            _item("x", "unrelated.txt", 99),
        ]
    )
    requested: list[str] = []

    def fake_download(client_: Any, code: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        requested.append(code)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "a.txt").write_text("alpha")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)
    drill = run_restore_drill(client, job, tmp_path / "drill")
    assert drill["ok"] and requested == ["legacy"]

    with pytest.raises(GofileError) as exc:
        run_restore_drill(FolderClient([_item("x", "unrelated.txt", 1)]), job, tmp_path / "d2")
    assert exc.value.code == "NOT_FOUND"
    with pytest.raises(GofileError) as exc:
        run_restore_drill(object(), job, tmp_path / "d3")
    assert exc.value.code == "INVALID_INPUT"


def test_prune_keeps_newest_backups_with_their_sidecars() -> None:
    job = BackupJob("nightly", Path("."), "folder", compression="none", retention=2)
    client = FolderClient(
        [
            _item("v1", "nightly-20260101T000000Z.tar", 1),
            _item("v1i", "nightly-20260101T000000Z.tar.gftidx.json", 1),
            _item("v2", "nightly-20260102T000000Z.tar", 2),
            _item("v2i", "nightly-20260102T000000Z.tar.gftidx.json", 2),
            _item("v3", "nightly-20260103T000000Z.tar", 3),
            _item("v3i", "nightly-20260103T000000Z.tar.gftidx.json", 3),
            _item("x", "other.tar", 9),
        ]
    )
    assert set(_prune_gofile(client, job)) == {"v1", "v1i"}
    assert set(client.deleted) == {"v1", "v1i"}

    # Nothing is deleted when every backup fits inside the retention window.
    small = BackupJob("nightly", Path("."), "folder", compression="none", retention=5)
    assert _prune_gofile(FolderClient(client.items), small) == []

    # Legacy repeated names still pair archive and sidecar by creation order.
    legacy = BackupJob("nightly", Path("."), "folder", compression="none", retention=1)
    old = FolderClient(
        [
            _item("a1", "nightly.tar", 1),
            _item("i1", "nightly.tar.gftidx.json", 1),
            _item("a2", "nightly.tar", 2),
            _item("i2", "nightly.tar.gftidx.json", 2),
            _item("i3", "nightly.tar.gftidx.json", 3),
        ]
    )
    assert set(_prune_gofile(old, legacy)) == {"a1", "i1", "i3"}


def test_backup_candidates_and_groups_skip_unrelated_objects() -> None:
    job = BackupJob("nightly", Path("."), "folder")
    client = FolderClient(
        [
            _item("a", "nightly.tar.gz", 1),
            {"name": "nightly.tar.gz", "createTime": 2},
            "not-a-dict",
            _item("b", "nightly-20260101T000000Z.tar.gz", 3),
            _item("c", "other.tar.gz", 4),
        ]
    )
    found = _backup_candidates(client, job)
    assert [item["id"] for item in found] == ["a", "b"]
    groups = _backup_groups(found)
    assert [[item["id"] for item in group] for group in groups] == [["b"], ["a"]]
    with pytest.raises(GofileError):
        _backup_candidates(object(), job)


def test_archive_suffix_recognises_every_supported_extension() -> None:
    assert _archive_suffix("nightly.tar.gz") == ".tar.gz"
    assert _archive_suffix("nightly.tar.zst") == ".tar.zst"
    assert _archive_suffix("nightly.tar.xz") == ".tar.xz"
    assert _archive_suffix("nightly.tar") == ".tar"
    assert _archive_suffix("notes.txt") == ""
    assert _archive_suffix("nightly.tar.gz.gftidx.json") == ""


def test_stamp_rank_orders_collision_counters_numerically() -> None:
    """`-1` is newer than the bare stamp even though '-' sorts before '.'."""
    assert _stamp_rank("nightly-20260101T000000Z.tar.gz") == (1, "20260101T000000Z", 0)
    assert _stamp_rank("nightly-20260101T000000Z-1.tar.gz") == (1, "20260101T000000Z", 1)
    assert _stamp_rank("nightly-20260101T000000Z-10.tar.gz.gftidx.json") == (
        1,
        "20260101T000000Z",
        10,
    )
    assert _stamp_rank("nightly/20260101T000000Z-2.tar.zst") == (1, "20260101T000000Z", 2)
    # Legacy and unparsable names rank below every timestamped name.
    assert _stamp_rank("nightly.tar.gz") == (0, "", 0)
    assert _stamp_rank("nightly-20260101T000000.tar.gz") == (0, "", 0)
    assert _stamp_rank("") == (0, "", 0)


def test_same_second_backups_rank_by_collision_counter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("alpha")
    job = BackupJob("nightly", source, "folder", retention=1)
    # Four runs inside one second: only the collision counter tells them apart.
    client = FolderClient(
        [
            _item("first", "nightly-20260101T000000Z.tar.gz", 5),
            _item("second", "nightly-20260101T000000Z-1.tar.gz", 5),
            _item("tenth", "nightly-20260101T000000Z-10.tar.gz", 5),
            _item("third", "nightly-20260101T000000Z-2.tar.gz", 5),
        ]
    )
    annotated = {item["id"]: item for item in _backup_candidates(client, job)}
    assert _recency(annotated["tenth"]) == (5, 1, "20260101T000000Z", 10, "tenth")
    assert _recency(annotated["first"]) == (5, 1, "20260101T000000Z", 0, "first")
    # Retention keeps the newest run and prunes the three older ones.
    assert set(_prune_gofile(client, job)) == {"first", "second", "third"}
    assert set(client.deleted) == {"first", "second", "third"}

    requested: list[str] = []

    def fake_download(client_: Any, code: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        requested.append(code)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "a.txt").write_text("alpha")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)
    drill = run_restore_drill(client, job, tmp_path / "drill")
    assert drill["ok"] and requested == ["tenth"]
    assert drill["restore"]["archive"]["name"] == "nightly-20260101T000000Z-10.tar.gz"


class FakeStorage:
    def __init__(self, keys: list[str], payload: bytes) -> None:
        self.keys = keys
        self.payload = payload
        self.deleted: list[str] = []
        self.downloaded: list[str] = []

    def list(self, prefix: str) -> list[str]:
        return [key for key in self.keys if key.startswith(prefix + "/")]

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.keys.remove(key)

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        self.downloaded.append(key)
        Path(destination).write_bytes(self.payload)
        return {"ok": True}


def test_same_second_storage_backups_rank_by_collision_counter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("alpha")
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as tar:
        info = tarfile.TarInfo("a.txt")
        info.size = len(b"alpha")
        tar.addfile(info, io.BytesIO(b"alpha"))
    job = BackupJob("nightly", source, "folder", retention=1, storage="local")
    storage = FakeStorage(
        [
            "nightly/20260101T000000Z.tar.gz",
            "nightly/20260101T000000Z-1.tar.gz",
            "nightly/20260101T000000Z-2.tar.gz",
            "other/20260101T000000Z.tar.gz",
        ],
        payload.getvalue(),
    )
    monkeypatch.setattr(backup_spec.drill, "_open_storage", lambda job_: storage)
    monkeypatch.setattr(backup_spec.storage, "_open_storage", lambda job_: storage)
    assert _prune_storage(storage, job) == [
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260101T000000Z-1.tar.gz",
    ]
    assert storage.deleted == [
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260101T000000Z-1.tar.gz",
    ]
    drill = run_restore_drill(FolderClient([]), job, tmp_path / "drill")
    assert drill["ok"] and storage.downloaded == ["nightly/20260101T000000Z-2.tar.gz"]


class ExplodingClient:
    """Any remote listing before local validation is a test failure."""

    def walk(self, folder_id: str) -> list[dict[str, Any]]:
        raise AssertionError("remote listing must not run before the job name is validated")


@pytest.mark.parametrize(
    "name",
    [
        "../x",
        "a/b",
        "a\\b",
        "con",
        ".gft-hidden",
        "a:b",
        "a\x00b",
        "n" * 256,
    ],
)
def test_archive_name_rejects_unsafe_job_names(name: str) -> None:
    with pytest.raises(GofileError) as excinfo:
        _archive_name(BackupJob(name, Path("."), "f"))
    assert excinfo.value.code == "UNSAFE_PATH"


@pytest.mark.parametrize("name", ["../x", "x.", "x ", "team/nightly"])
def test_backup_job_rejects_unsafe_name_before_any_remote_call(name: str, tmp_path: Path) -> None:
    job = BackupJob(name, tmp_path, "missing-folder")
    with pytest.raises(GofileError) as excinfo:
        run_backup_job(ExplodingClient(), job)
    assert excinfo.value.code == "UNSAFE_PATH"


def test_storage_backup_rejects_unsafe_name_before_touching_storage(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("a")
    root = tmp_path / "store"
    job = BackupJob(
        "../../escape",
        source,
        "f",
        storage="local",
        storage_options={"root": str(root)},
    )
    with pytest.raises(GofileError) as excinfo:
        run_backup_job(ExplodingClient(), job)
    assert excinfo.value.code == "UNSAFE_PATH"
    assert not root.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src"]


def test_restore_drill_rejects_unsafe_name_before_touching_workdir(tmp_path: Path) -> None:
    job = BackupJob("../x", tmp_path, "f")
    workdir = tmp_path / "work"
    with pytest.raises(GofileError) as excinfo:
        run_restore_drill(ExplodingClient(), job, workdir)
    assert excinfo.value.code == "UNSAFE_PATH"
    assert not workdir.exists()


def test_next_archive_name_validates_candidate_before_listing() -> None:
    job = BackupJob("a" * 240, Path("."), "f")  # 247 bytes with the extension
    with pytest.raises(GofileError) as excinfo:
        _next_archive_name(ExplodingClient(), job)
    assert excinfo.value.code == "UNSAFE_PATH"
