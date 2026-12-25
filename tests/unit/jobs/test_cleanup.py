"""`gft cleanup` previews and removes orphaned `gft-download-check-*` directories."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from gofile_tool.cli.engine import run as cli_run
from gofile_tool.errors import GofileError
from gofile_tool.jobs.temp_downloads.cleanup import (
    PREFIX,
    RESUME_PREFIX,
    RESUME_SUFFIX,
    cleanup_resume_journals,
    cleanup_temp_dirs,
)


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


def _journal(root: Path, digest: str, age: float = 0.0, size: int = 12) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{RESUME_PREFIX}{digest}{RESUME_SUFFIX}"
    path.write_text("x" * size, encoding="utf-8")
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
    return path


def test_resume_journal_preview_and_apply(tmp_path: Path) -> None:
    stale = _journal(tmp_path, "a" * 64, age=40 * 86400)
    fresh = _journal(tmp_path, "b" * 64)
    telemetry = tmp_path / "journal.jsonl"
    telemetry.write_text("{}\n", encoding="utf-8")
    lock = tmp_path / "gft.lock"
    lock.write_text("", encoding="utf-8")
    other = tmp_path / "gft.pack-resume.notjson.txt"
    other.write_text("", encoding="utf-8")

    preview = cleanup_resume_journals(str(tmp_path))
    assert preview["applied"] is False and preview["removed"] == 0
    assert preview["would_remove"] == [str(stale)]
    assert preview["skipped_recent"] == 1
    assert preview["bytes_reclaimable"] == 12
    assert stale.exists() and fresh.exists()

    applied = cleanup_resume_journals(str(tmp_path), apply=True)
    assert applied["removed"] == 1 and applied["paths"] == [str(stale)]
    assert applied["failed"] == []
    assert not stale.exists()
    assert fresh.exists() and telemetry.exists() and lock.exists() and other.exists()


def test_resume_journal_threshold_is_configurable(tmp_path: Path) -> None:
    recent = _journal(tmp_path, "c" * 64, age=3600)
    assert cleanup_resume_journals(str(tmp_path), apply=True)["removed"] == 0
    assert cleanup_resume_journals(str(tmp_path), apply=True, older_than=1800)["removed"] == 1
    assert not recent.exists()


def test_resume_journal_rejects_negative_threshold_and_symlinked_root(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="--resume-older-than must not be negative"):
        cleanup_resume_journals(str(tmp_path), older_than=-1)
    real = tmp_path / "state"
    real.mkdir()
    link = tmp_path / "linked"
    link.symlink_to(real)
    with pytest.raises(GofileError, match="must not be a symlink"):
        cleanup_resume_journals(str(link))


def test_resume_journal_missing_state_directory_is_not_an_error(tmp_path: Path) -> None:
    result = cleanup_resume_journals(str(tmp_path / "absent"))
    assert result["removed"] == 0 and result["would_remove"] == []
    assert result["root"] == str(tmp_path / "absent")


def test_resume_journal_symlink_and_unreadable_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _journal(tmp_path, "d" * 64, age=40 * 86400)
    link = tmp_path / f"{RESUME_PREFIX}{'e' * 64}{RESUME_SUFFIX}"
    link.symlink_to(target)
    result = cleanup_resume_journals(str(tmp_path), apply=True, older_than=0)
    assert str(link) not in result["paths"]
    assert result["removed"] == 1 and not target.exists()

    def boom(self: Path, *args: object, **kwargs: object) -> object:
        if self.name == "state":
            raise PermissionError("denied")
        return original(self, *args, **kwargs)

    original = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", boom)
    state = tmp_path / "state"
    state.mkdir()
    with pytest.raises(GofileError, match="Cannot read state directory"):
        cleanup_resume_journals(str(state))


def test_resume_journal_unlink_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _journal(tmp_path, "f" * 64, age=40 * 86400)

    def deny(self: Path, *args: object, **kwargs: object) -> None:
        raise OSError("denied")

    monkeypatch.setattr(Path, "unlink", deny)
    result = cleanup_resume_journals(str(tmp_path), apply=True)
    assert result["removed"] == 0
    assert result["failed"] and result["paths"] == []


def test_cli_cleanup_sweeps_both_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = tmp_path / "gofile-tool"
    stale = _journal(state, "1" * 64, age=40 * 86400)
    orphan = _orphan(tmp_path, "old", age=2 * 86400)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    env, code, _ = cli_run(["cleanup", str(tmp_path), "--resume-older-than", "1s", "--json"])
    assert code == 0 and env["ok"] is True
    data = env["data"]
    assert data["resume_journals"]["would_remove"] == [str(stale)]
    assert data["resume_journals"]["root"] == str(state)
    assert str(orphan) in data["would_remove"]
    env, code, _ = cli_run(
        [
            "cleanup",
            str(tmp_path),
            "--older-than",
            "1s",
            "--resume-older-than",
            "1s",
            "--apply",
            "--json",
        ]
    )
    assert code == 0 and env["ok"] is True
    assert env["data"]["removed"] == 2
    assert env["data"]["resume_journals"]["removed"] == 1
    assert not stale.exists() and not orphan.exists()


def test_resume_journal_vanished_entry_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = _journal(tmp_path, "9" * 64, age=40 * 86400)
    original = Path.lstat

    def race(self: Path) -> object:
        if self.name == stale.name:
            raise FileNotFoundError(self)
        return original(self)

    monkeypatch.setattr(Path, "lstat", race)
    result = cleanup_resume_journals(str(tmp_path), apply=True)
    assert result["removed"] == 0 and result["would_remove"] == []
    assert stale.exists()
