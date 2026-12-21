"""`gft cleanup` previews and removes orphaned `gft-download-check-*` directories."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from gofile_tool.cli.engine import run as cli_run
from gofile_tool.errors import GofileError
from gofile_tool.jobs.temp_downloads.cleanup import PREFIX, cleanup_temp_dirs


def _orphan(root: Path, name: str, age: float = 0.0) -> Path:
    path = root / f"{PREFIX}{name}"
    path.mkdir()
    (path / "payload.bin").write_bytes(b"x")
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
    return path


def test_preview_is_default_and_apply_removes_only_old(tmp_path: Path) -> None:
    old = _orphan(tmp_path, "old", age=2 * 86400)
    fresh = _orphan(tmp_path, "fresh")
    (tmp_path / "unrelated").mkdir()

    preview = cleanup_temp_dirs(str(tmp_path))
    assert preview["applied"] is False
    assert preview["removed"] == 0
    assert preview["would_remove"] == [str(old)]
    assert preview["skipped_recent"] == 1
    assert old.exists() and fresh.exists()

    applied = cleanup_temp_dirs(str(tmp_path), apply=True)
    assert applied["removed"] == 1
    assert applied["paths"] == [str(old)]
    assert applied["failed"] == []
    assert not old.exists() and fresh.exists()


def test_zero_age_sweeps_every_candidate(tmp_path: Path) -> None:
    fresh = _orphan(tmp_path, "fresh")
    result = cleanup_temp_dirs(str(tmp_path), apply=True, older_than=0)
    assert result["removed"] == 1
    assert result["skipped_recent"] == 0
    assert not fresh.exists()


def test_negative_older_than_rejected(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="must not be negative"):
        cleanup_temp_dirs(str(tmp_path), older_than=-1)


def test_root_must_be_an_existing_directory(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="existing directory"):
        cleanup_temp_dirs(str(tmp_path / "missing"))
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(GofileError, match="existing directory"):
        cleanup_temp_dirs(str(link))


def test_symlink_and_file_children_are_never_touched(tmp_path: Path) -> None:
    target = tmp_path / "precious"
    target.mkdir()
    (target / "keep.txt").write_text("x")
    link = tmp_path / f"{PREFIX}link"
    link.symlink_to(target, target_is_directory=True)
    plain = tmp_path / f"{PREFIX}note.txt"
    plain.write_text("x")

    result = cleanup_temp_dirs(str(tmp_path), apply=True, older_than=0)
    assert result["removed"] == 0
    assert result["skipped_unsafe"] == 2
    assert link.is_symlink()
    assert plain.exists()
    assert (target / "keep.txt").exists()


def test_child_vanished_between_listing_and_lstat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    orphan = _orphan(tmp_path, "gone", age=99999)
    original = Path.lstat

    def vanish(self: Path) -> os.stat_result:
        if self == orphan:
            raise OSError("vanished")
        return original(self)

    monkeypatch.setattr(Path, "lstat", vanish)
    result = cleanup_temp_dirs(str(tmp_path), apply=True, older_than=0)
    assert result["skipped_unsafe"] == 1
    assert result["removed"] == 0


def test_unreadable_root_reports_invalid_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: Path) -> object:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "iterdir", boom)
    with pytest.raises(GofileError, match="Cannot read cleanup root"):
        cleanup_temp_dirs(str(tmp_path))


def test_rmtree_failure_is_reported_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    orphan = _orphan(tmp_path, "stuck", age=99999)

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("busy")

    monkeypatch.setattr("gofile_tool.jobs.temp_downloads.cleanup.shutil.rmtree", boom)
    result = cleanup_temp_dirs(str(tmp_path), apply=True, older_than=0)
    assert result["failed"] == [str(orphan)]
    assert result["removed"] == 0
    assert orphan.exists()


def test_default_root_is_os_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "gofile_tool.jobs.temp_downloads.cleanup.tempfile.gettempdir",
        lambda: str(tmp_path),
    )
    result = cleanup_temp_dirs()
    assert result["root"] == str(tmp_path)


def test_cli_preview_then_apply(tmp_path: Path) -> None:
    old = _orphan(tmp_path, "old", age=2 * 86400)

    env, code, _ = cli_run(["cleanup", str(tmp_path), "--json"])
    assert code == 0 and env["ok"] is True
    assert env["data"]["applied"] is False
    assert str(old) in env["data"]["would_remove"]
    assert old.exists()

    env, code, _ = cli_run(["cleanup", str(tmp_path), "--older-than", "1s", "--apply", "--json"])
    assert code == 0 and env["ok"] is True
    assert env["data"]["removed"] == 1
    assert env["data"]["applied"] is True
    assert not old.exists()


def test_cli_rejects_foreign_options(tmp_path: Path) -> None:
    env, code, _ = cli_run(["cleanup", str(tmp_path), "--summary", "--json"])
    assert code != 0
    assert "not used by 'gft cleanup'" in env["error"]["message"]
