"""Backup execution against storage plugins, pruning, and Gofile targets."""

from __future__ import annotations

import inspect
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component

from .model import BackupJob
from .naming import (
    _archive_extension,
    _archive_name,
    _backup_candidates,
    _backup_groups,
    _group_order,
    _next_archive_name,
    _stamp_rank,
)


def _plugin_options(plugin: type, label: str, options: dict[str, Any]) -> dict[str, Any]:
    """Reject option names the plugin constructor does not accept.

    A typo in a job spec must be an operator-visible ``INVALID_INPUT``, not a raw
    ``TypeError`` from the constructor.
    """
    parameters = inspect.signature(plugin).parameters
    accepts_any = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
    )
    unknown = [] if accepts_any else sorted(set(options) - set(parameters))
    if unknown:
        raise GofileError("INVALID_INPUT", f"Unknown {label} storage options: {unknown}")
    return options


def _open_storage(job: BackupJob) -> Any:
    """Instantiate the configured storage plugin without implicit credentials."""
    options = dict(job.storage_options)
    if job.storage == "local":
        from gofile_tool.storage.local import LocalStorage

        root = options.pop("root", None)
        if not root:
            raise GofileError("INVALID_INPUT", "local storage requires storage_options.root")
        if options:
            raise GofileError("INVALID_INPUT", f"Unknown local storage options: {sorted(options)}")
        return LocalStorage(str(root))
    if job.storage == "s3":
        from gofile_tool.storage.s3 import S3Storage

        bucket = options.pop("bucket", None)
        if not bucket:
            raise GofileError("INVALID_INPUT", "s3 storage requires storage_options.bucket")
        return S3Storage(str(bucket), **_plugin_options(S3Storage, "s3", options))
    if job.storage == "webdav":
        from gofile_tool.storage.webdav import WebDAVStorage

        base_url = options.pop("base_url", None)
        if not base_url:
            raise GofileError("INVALID_INPUT", "webdav storage requires storage_options.base_url")
        return WebDAVStorage(str(base_url), **_plugin_options(WebDAVStorage, "webdav", options))
    if job.storage == "sftp":
        from gofile_tool.storage.sftp import SFTPStorage

        host = options.pop("host", None)
        username = options.pop("username", None)
        if not host or not username:
            raise GofileError(
                "INVALID_INPUT", "sftp storage requires storage_options.host and username"
            )
        return SFTPStorage(
            str(host), username=str(username), **_plugin_options(SFTPStorage, "sftp", options)
        )
    raise GofileError("INVALID_INPUT", f"Unsupported backup storage plugin: {job.storage!r}")


def _versioned_key(storage: Any, job: BackupJob) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = f"{job.name}/{stamp}{_archive_extension(job.compression)}"
    key = base
    counter = 1
    while storage.exists(key):
        key = f"{job.name}/{stamp}-{counter}{_archive_extension(job.compression)}"
        counter += 1
    return key


def _storage_rank(key: str) -> tuple[int, str, int, str]:
    """Order storage keys oldest-first; same-second runs rank by collision counter."""
    return (*_stamp_rank(key), key)


_STORAGE_STAMP = re.compile(r"^\d{8}T\d{6}Z(?:-\d+)?$")


def _is_storage_backup(job: BackupJob, key: str) -> bool:
    """Report whether `key` is exactly the archive layout `_versioned_key` writes.

    Retention deletes what `list()` returns, so anything else under the prefix (a
    stray object, a sibling job's key from a loose backend, a directory entry) must
    never be treated as a prunable backup.
    """
    parent, _, name = key.rpartition("/")
    extension = _archive_extension(job.compression)
    if parent != job.name or not name.endswith(extension):
        return False
    return _STORAGE_STAMP.fullmatch(name[: -len(extension)]) is not None


def _storage_backup_keys(job: BackupJob, keys: list[str]) -> list[str]:
    return [key for key in keys if _is_storage_backup(job, key)]


def _close_storage(storage: Any) -> None:
    """Release plugin-owned network resources (HTTP sessions, SFTP transports)."""
    closer = getattr(storage, "close", None)
    if callable(closer):
        closer()


def _prune_storage(storage: Any, job: BackupJob) -> list[str]:
    if job.retention <= 0:
        return []
    keys = sorted(_storage_backup_keys(job, storage.list(job.name)), key=_storage_rank)
    doomed = keys[: -job.retention]
    for key in doomed:
        storage.delete(key)
    return doomed


def _prune_gofile(client: Any, job: BackupJob) -> list[str]:
    if job.retention <= 0:
        return []
    walk = getattr(client, "walk", None)
    delete = getattr(client, "delete", None)
    if not callable(walk) or not callable(delete):
        raise GofileError(
            "INVALID_INPUT", "This client cannot enforce backup retention; upgrade the SDK"
        )
    # A backup is one archive plus its optional index sidecar.  Timestamped names
    # group by name; legacy repeated names pair by creation order.
    groups = _backup_groups(_backup_candidates(client, job))
    if len(groups) <= job.retention:
        return []
    groups.sort(key=_group_order)
    # retention >= 1 here and every group holds at least one object, so `doomed` is non-empty.
    doomed = [str(item["id"]) for group in groups[: -job.retention] for item in group]
    delete(doomed)
    return doomed


def _run_storage_backup(job: BackupJob) -> dict[str, Any]:
    from gofile_tool.transfers.archive import build_deterministic_archive

    storage = _open_storage(job)
    try:
        key = _versioned_key(storage, job)
        with tempfile.TemporaryDirectory(prefix="gft-backup-job-") as tmp:
            archive_path = Path(tmp) / _archive_name(job)
            stats = build_deterministic_archive(
                job.source,
                archive_path,
                compression=job.compression,
                include=job.include,
                exclude=job.exclude,
                min_size=job.min_size,
                max_size=job.max_size,
                max_files=job.max_files,
            )
            uploaded = storage.upload(archive_path, key)
        pruned = _prune_storage(storage, job)
    finally:
        _close_storage(storage)
    return {
        "ok": True,
        "job": job.name,
        "storage": job.storage,
        "key": key,
        "upload": uploaded,
        "stats": stats,
        "pruned": pruned,
    }


def run_backup_job(client: Any, job: BackupJob, **overrides: Any) -> dict[str, Any]:
    """Execute one declarative job against Gofile or a configured storage plugin."""
    # Reject a hostile job name before any remote listing, storage access or
    # temporary directory is touched.
    component(job.name)
    if not job.source.is_dir() or job.source.is_symlink():
        raise GofileError("INVALID_INPUT", f"Backup source is not a real directory: {job.source}")
    if job.storage != "gofile":
        return _run_storage_backup(job)
    from gofile_tool.transfers.archive import archive_upload

    options: dict[str, Any] = {
        "compression": job.compression,
        "with_index": job.compression in ("none", "zst"),
        "archive_name": _next_archive_name(client, job),
        "include": job.include,
        "exclude": job.exclude,
        "min_size": job.min_size,
        "max_size": job.max_size,
        "max_files": job.max_files,
    }
    options.update(overrides)
    result = archive_upload(client, job.source, folder_id=job.folder_id, **options)
    pruned = _prune_gofile(client, job)
    return {
        "ok": True,
        "job": job.name,
        "storage": job.storage,
        "archive_name": options["archive_name"],
        "result": result,
        "pruned": pruned,
    }
