"""Archive naming, timestamp ranking, and retention grouping."""

from __future__ import annotations

import re
import time
from typing import Any, Mapping, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component

from .model import BackupJob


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
        """Sort legacy objects by creation time, then by id."""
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
