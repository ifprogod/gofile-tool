"""Backup job, storage, and drill reject unsafe names before any side effect."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _archive_name,
    _next_archive_name,
    run_backup_job,
    run_restore_drill,
)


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
