"""Declarative, validated backup jobs and automated restore drills.

Job files are JSON (Python 3.9+) or TOML (Python 3.11+, or ``tomli`` when
installed).  A job describes *what* to protect; credentials stay in the
existing token/keyring/environment mechanisms and are never stored in the spec.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component


@dataclass(frozen=True)
class BackupJob:
    name: str
    source: Path
    folder_id: str
    compression: str = "gz"
    schedule: Optional[str] = None
    include: Optional[str] = None
    exclude: Optional[str] = None
    min_size: int = 0
    max_size: Optional[int] = None
    max_files: int = 1_000_000
    retention: int = 0
    verify: bool = True
    storage: str = "gofile"
    storage_options: Mapping[str, Any] = field(default_factory=dict)


# Transport objects are injected programmatically by tests and embedders; a
# declarative job file cannot carry them.
_PROGRAMMATIC_STORAGE_OPTIONS = frozenset({"client", "session", "sftp_client"})


def _toml_loads(text: str) -> dict[str, Any]:
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ImportError:
            raise GofileError(
                "INVALID_INPUT", "TOML job files require Python 3.11+ or `pip install tomli`"
            ) from None
    return dict(tomllib.loads(text))


def load_job_spec(path: str | os.PathLike[str]) -> BackupJob:
    spec_path = Path(os.path.abspath(Path(path).expanduser()))
    if not spec_path.is_file() or spec_path.is_symlink():
        raise GofileError("INVALID_INPUT", f"Backup job spec is not a regular file: {spec_path}")
    text = spec_path.read_text(encoding="utf-8")
    if spec_path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            raise GofileError("SCHEMA_ERROR", "Backup job JSON is malformed") from None
    elif spec_path.suffix.lower() == ".toml":
        data = _toml_loads(text)
    else:
        raise GofileError("INVALID_INPUT", "Backup job spec must be .json or .toml")
    if not isinstance(data, dict):
        raise GofileError("SCHEMA_ERROR", "Backup job root must be an object")
    return parse_job_spec(data, base_dir=spec_path.parent)


def parse_job_spec(data: Mapping[str, Any], *, base_dir: Path) -> BackupJob:
    unknown = set(data) - {
        "name",
        "source",
        "folder_id",
        "compression",
        "schedule",
        "include",
        "exclude",
        "min_size",
        "max_size",
        "max_files",
        "retention",
        "verify",
        "storage",
        "storage_options",
    }
    if unknown:
        raise GofileError("SCHEMA_ERROR", f"Unknown backup job fields: {sorted(unknown)}")
    name = data.get("name")
    source = data.get("source")
    folder_id = data.get("folder_id")
    if not isinstance(name, str) or not name.strip():
        raise GofileError("INVALID_INPUT", "Backup job requires a non-empty name")
    if not isinstance(source, str) or not source:
        raise GofileError("INVALID_INPUT", "Backup job requires a source directory")
    if not isinstance(folder_id, str) or not folder_id:
        raise GofileError("INVALID_INPUT", "Backup job requires folder_id")
    compression = str(data.get("compression", "gz"))
    if compression not in ("gz", "zst", "xz", "none"):
        raise GofileError("INVALID_INPUT", f"Unsupported backup compression: {compression!r}")
    retention = data.get("retention", 0)
    max_files = data.get("max_files", 1_000_000)
    min_size = data.get("min_size", 0)
    max_size = data.get("max_size")
    for label, value, low, high in (
        ("retention", retention, 0, 10_000),
        ("max_files", max_files, 1, 10_000_000),
        ("min_size", min_size, 0, 1 << 60),
    ):
        if type(value) is not int or not low <= value <= high:
            raise GofileError("INVALID_INPUT", f"Backup job {label} is out of range")
    if max_size is not None and (type(max_size) is not int or not 0 <= max_size <= 1 << 60):
        raise GofileError("INVALID_INPUT", "Backup job max_size is out of range")
    if max_size is not None and max_size < min_size:
        raise GofileError("INVALID_INPUT", "Backup job max_size must be >= min_size")
    verify = data.get("verify", True)
    if not isinstance(verify, bool):
        raise GofileError("INVALID_INPUT", "Backup job verify must be boolean")
    storage = str(data.get("storage", "gofile"))
    storage_options = data.get("storage_options", {})
    if not isinstance(storage_options, dict):
        raise GofileError("INVALID_INPUT", "Backup job storage_options must be an object")
    reserved = sorted(set(storage_options) & _PROGRAMMATIC_STORAGE_OPTIONS)
    if reserved:
        # A declarative spec can only carry data; transport objects are injected
        # programmatically and would fail deep inside the plugin otherwise.
        raise GofileError("INVALID_INPUT", f"Backup job storage_options cannot set: {reserved}")
    schedule = data.get("schedule")
    if schedule is not None and (not isinstance(schedule, str) or not schedule.strip()):
        raise GofileError("INVALID_INPUT", "Backup job schedule must be a non-empty string")
    source_path = (base_dir / source).resolve() if not Path(source).is_absolute() else Path(source)
    return BackupJob(
        name=name.strip(),
        source=source_path,
        folder_id=folder_id,
        compression=compression,
        schedule=schedule,
        include=_optional_str(data.get("include"), "include"),
        exclude=_optional_str(data.get("exclude"), "exclude"),
        min_size=min_size,
        max_size=max_size,
        max_files=max_files,
        retention=retention,
        verify=verify,
        storage=storage,
        storage_options=storage_options,
    )


def _optional_str(value: Any, label: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise GofileError("INVALID_INPUT", f"Backup job {label} must be a string")
    return value


def _archive_extension(compression: str) -> str:
    return {"gz": ".tar.gz", "zst": ".tar.zst", "xz": ".tar.xz", "none": ".tar"}[compression]


def _archive_name(job: BackupJob) -> str:
    """Return the job's archive file name, validated as one safe path component.

    Validation happens here, before any remote call or temporary directory is
    touched, so a hostile spec name (`../x`) fails with UNSAFE_PATH instead of
    escaping the work directory or surfacing a later network error.
    """
    extension = _archive_extension(job.compression)
    name = job.name
    if not any(name.endswith(suffix) for suffix in (".tar.gz", ".tar.zst", ".tar.xz", ".tar")):
        name += extension
    return component(name)


_INDEX_SUFFIX = ".gftidx.json"
_BACKUP_STAMP = re.compile(r"^\d{8}T\d{6}Z(-\d+)?$")
_ARCHIVE_SUFFIXES = (".tar.gz", ".tar.zst", ".tar.xz", ".tar")


def _archive_suffix(name: str) -> str:
    for suffix in _ARCHIVE_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return ""


def _classify_backup_name(job: BackupJob, name: str) -> Optional[tuple[str, str, bool]]:
    """Return `(kind, base_name, versioned)` when `name` is a backup of this job.

    Both the legacy fixed name (`nightly.tar.gz`) and timestamped names
    (`nightly-20260101T000000Z.tar.gz`) are recognised, with or without the
    seekable-index sidecar.
    """
    base = _archive_name(job)
    kind = "archive"
    if name.endswith(_INDEX_SUFFIX):
        kind = "index"
        name = name[: -len(_INDEX_SUFFIX)]
    if name == base:
        return kind, base, False
    suffix = _archive_suffix(base)
    if not suffix or not name.startswith(base[: -len(suffix)] + "-") or not name.endswith(suffix):
        return None
    stamp = name[len(base) - len(suffix) + 1 : len(name) - len(suffix)]
    if not _BACKUP_STAMP.match(stamp):
        return None
    return kind, name, True


def _backup_candidates(client: Any, job: BackupJob) -> list[dict[str, Any]]:
    """List the remote objects that belong to `job`, annotated with kind and base name."""
    walk = getattr(client, "walk", None)
    if not callable(walk):
        raise GofileError("INVALID_INPUT", "This client cannot enumerate backups; upgrade the SDK")
    found: list[dict[str, Any]] = []
    for item in walk(job.folder_id):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        classified = _classify_backup_name(job, str(item.get("name", "")))
        if classified is None:
            continue
        kind, base, versioned = classified
        found.append({**item, "_kind": kind, "_base": base, "_versioned": versioned})
    return found


def _created(item: Mapping[str, Any]) -> int:
    return int(item.get("createTime") or 0)


def _backup_groups(candidates: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group objects into backups: timestamped name, or time rank for legacy names."""
    versioned: dict[str, list[dict[str, Any]]] = {}
    legacy_archives: list[dict[str, Any]] = []
    legacy_indexes: list[dict[str, Any]] = []
    for item in candidates:
        if item["_versioned"]:
            versioned.setdefault(str(item["_base"]), []).append(item)
        elif item["_kind"] == "archive":
            legacy_archives.append(item)
        else:
            legacy_indexes.append(item)

    def order(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(items, key=lambda i: (_created(i), str(i.get("id"))))

    legacy_archives, legacy_indexes = order(legacy_archives), order(legacy_indexes)
    groups = list(versioned.values())
    for index, archive in enumerate(legacy_archives):
        group = [archive]
        if index < len(legacy_indexes):
            group.append(legacy_indexes[index])
        groups.append(group)
    groups.extend([[item] for item in legacy_indexes[len(legacy_archives) :]])
    return groups


_BACKUP_STAMP_TAIL = re.compile(r"(?:^|[-/])(\d{8}T\d{6}Z)(?:-(\d+))?$")


def _stamp_rank(name: str) -> tuple[int, str, int]:
    """Rank a backup name by its embedded stamp and collision counter.

    Plain string order is wrong here: ``-1`` sorts before the extension dot, so
    ``nightly-<stamp>-1.tar.gz`` would look older than ``nightly-<stamp>.tar.gz``
    even though it is the later run.
    """
    stem = name[: -len(_INDEX_SUFFIX)] if name.endswith(_INDEX_SUFFIX) else name
    suffix = _archive_suffix(stem)
    core = stem[: -len(suffix)] if suffix else stem
    match = _BACKUP_STAMP_TAIL.search(core)
    if match is None:
        return (0, "", 0)
    return (1, match.group(1), int(match.group(2) or 0))


def _recency(item: Mapping[str, Any]) -> tuple[int, int, str, int, str]:
    """Order annotated backup objects oldest-first: time, then stamp, then counter."""
    rank = _stamp_rank(str(item.get("name", ""))) if item.get("_versioned") else (0, "", 0)
    return (_created(item), *rank, str(item.get("id", "")))


def _group_order(group: list[dict[str, Any]]) -> tuple[int, int, str, int, str]:
    """Order backups by archive age; an orphan sidecar never outranks a real backup."""
    archives = [item for item in group if item["_kind"] == "archive"]
    if not archives:
        return (-1, 0, "", 0, min(str(item.get("name", "")) for item in group))
    return max(_recency(item) for item in archives)


def _next_archive_name(client: Any, job: BackupJob) -> str:
    """Return a unique timestamped archive name so repeated runs never collide."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = _archive_name(job)
    suffix = _archive_suffix(base)
    stem = base[: -len(suffix)] if suffix else base
    # Validate the first candidate before any remote listing.
    name = component(f"{stem}-{stamp}{suffix}")
    existing: set[str] = set()
    walk = getattr(client, "walk", None)
    if callable(walk):
        existing = {
            str(item.get("name", "")) for item in walk(job.folder_id) if isinstance(item, dict)
        }
    counter = 1
    while name in existing:
        name = component(f"{stem}-{stamp}-{counter}{suffix}")
        counter += 1
    return name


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
