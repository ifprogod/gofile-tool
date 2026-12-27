"""`gft state`: read-only inventory of journals, queues, locks, caches, and config."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import local_state
from gofile_tool.errors import GofileError


def _write(path: Path, size: int = 4) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def _args(**overrides: Any) -> Any:
    argv: list[str] = []
    for flag, value in overrides.items():
        argv.extend([f"--{flag.replace('_', '-')}", str(value)])
    return local_state.state_parser().parse_args(argv)


def test_state_reports_journal_entries_bytes_and_newest(tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    _write(jobs / "a.journal", 8)
    _write(jobs / "nested" / "b.journal", 4)
    report = local_state.state_report(_args(job_dir=jobs))
    root = next(item for item in report["roots"] if item["kind"] == "journals")
    assert root["exists"] is True
    assert root["entries"] == 3  # two files and the nested directory itself
    assert root["bytes"] == 12
    assert root["newest"] is not None
    assert report["network_access"] is False


def test_state_counts_missing_roots_without_creating_them(tmp_path: Path) -> None:
    missing = tmp_path / "nothing-here"
    report = local_state.state_report(_args(job_dir=missing, queue_dir=tmp_path / "q"))
    kinds = [item["kind"] for item in report["roots"]]
    assert kinds[:2] == ["journals", "queue"]
    assert missing.exists() is False
    journal = report["roots"][0]
    assert journal == {
        "kind": "journals",
        "path": str(missing),
        "exists": False,
        "symlink": False,
        "entries": 0,
        "bytes": 0,
        "newest": None,
        "truncated": False,
        "symlinks": 0,
    }
    assert report["totals"]["missing"] >= 2


def test_state_skips_symlinks_inside_and_at_the_root(tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    _write(jobs / "real.journal", 2)
    (jobs / "link.journal").symlink_to(jobs / "real.journal")
    report = local_state.state_report(_args(job_dir=jobs))
    root = report["roots"][0]
    assert root["symlinks"] == 1
    assert root["bytes"] == 2

    linked = tmp_path / "linked-root"
    linked.symlink_to(jobs)
    report = local_state.state_report(_args(job_dir=linked))
    root = report["roots"][0]
    assert root["symlink"] is True
    assert root["entries"] == 0


def test_state_stops_walking_at_the_entry_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    for index in range(3):
        _write(jobs / f"{index}.journal", 1)
    monkeypatch.setattr(local_state, "MAX_ENTRIES", 2)
    report = local_state.state_report(_args(job_dir=jobs))
    assert report["roots"][0]["truncated"] is True
    assert report["totals"]["truncated"] is True


def test_state_reports_a_single_file_root(tmp_path: Path) -> None:
    profiles = _write(tmp_path / "profiles.json", 7)
    report = local_state.state_report(_args(job_dir=tmp_path / "jobs"))
    monkeypatch_root = profiles
    described = local_state._describe("profiles", monkeypatch_root)
    assert described["entries"] == 1
    assert described["bytes"] == 7
    assert report["totals"]["roots"] >= 5


def test_state_human_bytes_units() -> None:
    assert local_state.human_bytes(0) == "0 B"
    assert local_state.human_bytes(512) == "512 B"
    assert local_state.human_bytes(2048) == "2.0 KiB"
    assert local_state.human_bytes(3 * 1024 * 1024) == "3.0 MiB"
    assert local_state.human_bytes(5 * 1024**3) == "5.0 GiB"


def test_state_main_prints_the_envelope_as_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = local_state.state_main(["--job-dir", str(tmp_path / "jobs"), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["command"] == "state"
    assert payload["data"]["network_access"] is False
    assert payload["data"]["roots"][0]["kind"] == "journals"


def test_state_main_renders_a_plain_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "jobs" / "one.journal", 16)
    code = local_state.state_main(
        [
            "--job-dir",
            str(tmp_path / "jobs"),
            "--queue-dir",
            str(tmp_path / "q"),
            "--format",
            "plain",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "KIND" in out and "ENTRIES" in out
    assert "journals" in out and "queue" in out
    assert "missing" in out
    assert "2 root(s)" not in out  # every default root is listed, not just the two named
    assert "root(s);" in out


def test_state_main_maps_an_oserror_to_a_filesystem_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _explode(args: Any) -> dict[str, Any]:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(local_state, "state_report", _explode)
    code = local_state.state_main(["--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "FILESYSTEM_ERROR"
    assert payload["error"]["message"] == "No space left on device"


def test_state_parser_rejects_unknown_flags_without_echoing_them() -> None:
    with pytest.raises(GofileError) as error:
        local_state.state_main(["--token", "SECRET-VALUE", "--json"])
    assert error.value.code == "INVALID_INPUT"
    assert "SECRET-VALUE" not in str(error.value.as_dict()["message"])


def test_state_default_roots_follow_the_xdg_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    report = local_state.state_report(_args())
    paths = {item["kind"]: item["path"] for item in report["roots"]}
    assert paths["journals"] == str(tmp_path / "state" / "gofile-tool" / "jobs")
    assert paths["locks"] == str(tmp_path / "cache" / "gofile-tool" / "download-checks")
    assert paths["cache"] == str(tmp_path / "cache" / "gofile-tool" / "blobs")
    assert paths["policy"] == str(tmp_path / "config" / "gofile-tool" / "gft.policy.toml")


def test_state_reads_a_configured_policy_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = _write(tmp_path / "gft.policy.toml", 5)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr("gofile_tool.policy.policy_path", lambda explicit=None: policy)
    report = local_state.state_report(_args())
    root = next(item for item in report["roots"] if item["kind"] == "policy")
    assert root["path"] == str(policy)
    assert root["entries"] == 1
    assert root["bytes"] == 5


def test_state_tolerates_an_unreadable_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    _write(jobs / "one.journal", 1)
    real_scandir = os.scandir

    def _refuse(path: Any) -> Any:
        if Path(path) == jobs:
            raise PermissionError(13, "Permission denied")
        return real_scandir(path)

    monkeypatch.setattr(local_state.os, "scandir", _refuse)
    report = local_state.state_report(_args(job_dir=jobs))
    root = report["roots"][0]
    assert root["exists"] is True
    assert root["entries"] == 0


def test_state_counts_an_entry_whose_metadata_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    jobs.mkdir()

    class _Unreadable:
        path = str(jobs / "ghost.journal")

        def is_symlink(self) -> bool:
            return False

        def is_dir(self, follow_symlinks: bool = False) -> bool:
            return False

        def stat(self, follow_symlinks: bool = False) -> Any:
            raise OSError(5, "Input/output error")

    real_scandir = os.scandir
    monkeypatch.setattr(
        local_state.os,
        "scandir",
        lambda path: [_Unreadable()] if Path(path) == jobs else real_scandir(path),
    )
    report = local_state.state_report(_args(job_dir=jobs))
    root = report["roots"][0]
    assert root["entries"] == 1  # counted, but no size or mtime is invented
    assert root["bytes"] == 0
    assert root["newest"] is None
