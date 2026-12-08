"""Backup job spec: JSON/TOML loading, validation, and the restore drill."""

from __future__ import annotations

import builtins
import json
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _optional_str,
    _toml_loads,
    load_job_spec,
    parse_job_spec,
    run_backup_job,
    run_restore_drill,
)


def test_backup_job_spec_json_toml_and_validation(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    spec = {
        "name": "nightly",
        "source": "source",
        "folder_id": "abc",
        "compression": "zst",
        "include": "*.txt",
        "exclude": "tmp",
        "min_size": 1,
        "max_size": 100,
        "max_files": 10,
        "retention": 3,
        "verify": True,
        "storage": "local",
        "storage_options": {"root": "x"},
        "schedule": "1h",
    }
    json_path = tmp_path / "job.json"
    json_path.write_text(json.dumps(spec))
    job = load_job_spec(json_path)
    assert job.name == "nightly" and job.source == source.resolve()
    toml_path = tmp_path / "job.toml"
    toml_path.write_text('name="t"\nsource="."\nfolder_id="f"\n')
    assert load_job_spec(toml_path).name == "t"
    assert _optional_str(None, "x") is None
    with pytest.raises(GofileError):
        _optional_str(3, "x")
    with pytest.raises(GofileError):
        load_job_spec(tmp_path / "missing")
    bad = tmp_path / "job.bad"
    bad.write_text("{}")
    with pytest.raises(GofileError):
        load_job_spec(bad)
    malformed = tmp_path / "bad.json"
    malformed.write_text("{")
    with pytest.raises(GofileError):
        load_job_spec(malformed)
    array = tmp_path / "array.json"
    array.write_text("[]")
    with pytest.raises(GofileError):
        load_job_spec(array)
    symlink = tmp_path / "link.json"
    symlink.symlink_to(json_path)
    with pytest.raises(GofileError):
        load_job_spec(symlink)
    unknown = dict(spec, extra=1)
    with pytest.raises(GofileError):
        parse_job_spec(unknown, base_dir=tmp_path)
    for field, value in (
        ("name", ""),
        ("source", ""),
        ("folder_id", ""),
        ("compression", "rar"),
        ("retention", -1),
        ("max_files", 0),
        ("min_size", -1),
        ("max_size", -1),
        ("max_size", 0),
        ("verify", "yes"),
        ("storage_options", []),
        ("schedule", ""),
    ):
        candidate = dict(spec)
        candidate[field] = value
        if field == "max_size":
            candidate["min_size"] = 10
        with pytest.raises(GofileError):
            parse_job_spec(candidate, base_dir=tmp_path)
    absolute = dict(spec, source=str(source))
    assert parse_job_spec(absolute, base_dir=tmp_path).source == source
    assert _toml_loads('a="b"') == {"a": "b"}


def test_backup_and_restore_drill(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a").write_text("a")
    job = BackupJob("j", source, "folder", compression="none")
    calls: list[dict[str, Any]] = []
    import gofile_tool.transfers.archive as archive

    def fake_upload(client: Any, src: Path, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_upload", fake_upload)
    result = run_backup_job(object(), job)
    assert result["ok"] and calls[0]["with_index"] is True
    with pytest.raises(GofileError):
        run_backup_job(object(), BackupJob("j", tmp_path / "missing", "f"))

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "a").write_text("a")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "j.tar", "createTime": 1}]

    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill")
    assert drill["ok"] and drill["restored_files"] == 1

    def bad_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "a").write_text("different")
        (dest / "extra").write_text("x")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", bad_download)
    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill2")
    assert not drill["ok"] and drill["extra"] == ["extra"] and drill["mismatched"] == ["a"]

    def missing_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", missing_download)
    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill3")
    assert drill["missing"] == ["a"]

    def symlink_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "link").symlink_to(source / "a")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", symlink_download)
    with pytest.raises(GofileError):
        run_restore_drill(DrillClient(), job, tmp_path / "drill4")


def test_backup_toml_without_tomllib(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name in ("tomllib", "tomli"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(GofileError):
        _toml_loads('a="b"')


def test_backup_restore_drill_handles_directories(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "sub" / "f").write_text("x")
    job = BackupJob("j", source, "folder")

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        (dest / "sub").mkdir(parents=True)
        (dest / "sub" / "f").write_text("x")
        return {"ok": True}

    monkeypatch.setattr("gofile_tool.transfers.archive.archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "j.tar.gz", "createTime": 1}]

    result = run_restore_drill(DrillClient(), job, tmp_path / "drill")
    assert result["ok"] and result["expected_files"] == 1
