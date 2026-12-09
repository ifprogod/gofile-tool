"""Restore drill: download, extract, and verify a backup archive."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component

from .model import BackupJob
from .naming import _archive_name, _backup_candidates, _created, _recency
from .storage import _close_storage, _open_storage, _storage_backup_keys, _storage_rank


def _tree_digest(root: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise GofileError("UNSAFE_PATH", f"Restore drill found a symlink: {path}")
        if path.is_file():
            digest = hashlib.sha256()
            with open(path, "rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            entries[path.relative_to(root).as_posix()] = digest.hexdigest()
    return entries


def run_restore_drill(
    client: Any,
    job: BackupJob,
    workdir: str | os.PathLike[str],
) -> dict[str, Any]:
    """Restore the latest archive into an isolated directory and compare every file."""
    component(job.name)
    destination = Path(workdir)
    destination.mkdir(parents=True, exist_ok=True)
    restored = destination / "restored"
    if job.storage == "gofile":
        from gofile_tool.transfers.archive import archive_download

        archives = [item for item in _backup_candidates(client, job) if item["_kind"] == "archive"]
        if not archives:
            raise GofileError("NOT_FOUND", f"No backups found for job {job.name!r}")
        # Download one exact object by ID: repeated legacy names must not collide.
        latest = max(archives, key=_recency)
        result = archive_download(client, str(latest["id"]), restored, overwrite=True)
        result = {
            **result,
            "archive": {
                "id": str(latest["id"]),
                "name": str(latest.get("name", "")),
                "createTime": _created(latest),
            },
        }
    else:
        from gofile_tool.transfers.archive import SafeTarExtractor

        storage = _open_storage(job)
        try:
            keys = sorted(_storage_backup_keys(job, storage.list(job.name)), key=_storage_rank)
            if not keys:
                raise GofileError("NOT_FOUND", f"No backups found for job {job.name!r}")
            latest_key = keys[-1]
            archive_path = destination / _archive_name(job)
            result = storage.download(latest_key, archive_path)
        finally:
            _close_storage(storage)
        SafeTarExtractor.extract_all(archive_path, restored, overwrite=True)
    expected = _tree_digest(job.source)
    actual = _tree_digest(restored)
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    mismatched = sorted(
        name for name in set(expected) & set(actual) if expected[name] != actual[name]
    )
    ok = not missing and not extra and not mismatched
    return {
        "ok": ok,
        "job": job.name,
        "restore": result,
        "expected_files": len(expected),
        "restored_files": len(actual),
        "missing": missing,
        "extra": extra,
        "mismatched": mismatched,
    }
