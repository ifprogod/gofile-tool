"""Bounded, deterministic local upload plans without credentials or remote I/O.

Plans are previews, not authorizations to reopen files later. An executor must
revalidate source identity and use guarded file descriptors before transferring.
"""

import os
import stat
from pathlib import Path
from typing import Optional, TypedDict, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component
from gofile_tool.transfers.planning import _valid_integer_limit, select_files

DEFAULT_MAX_PLAN_FILES = 10_000_000
DEFAULT_MAX_PLAN_ENTRIES = 10_000_000
DEFAULT_MAX_PLAN_DEPTH = 1024


class _SourceIdentity(TypedDict):
    device: int
    inode: int
    mtime_ns: int
    ctime_ns: int


class _PlannedFile(TypedDict):
    ok: bool
    planned: bool
    name: str
    path: str
    file: str
    size: int
    source_identity: _SourceIdentity


class UploadPlan(TypedDict):
    """Result of planning one upload: per-file records, directories, and totals."""

    planned: bool
    operation: str
    files: list[_PlannedFile]
    directories: list[str]
    total: int
    total_bytes: int
    scanned_entries: int
    failed: int


def _prune_filtered_directories(
    directories: list[str],
    empty_source_dirs: set[str],
    files: list[_PlannedFile],
    filtered: bool,
) -> list[str]:
    if not filtered:
        return sorted(directories)
    needed: set[str] = set(empty_source_dirs)
    for empty_dir in list(empty_source_dirs):
        prefix = empty_dir.rpartition("/")[0]
        while prefix:
            needed.add(prefix)
            prefix = prefix.rpartition("/")[0]
    for item in files:
        prefix = item["path"].rpartition("/")[0]
        while prefix:
            needed.add(prefix)
            prefix = prefix.rpartition("/")[0]
    return sorted(d for d in directories if d in needed)


def _assert_no_symlink_ancestors(root: Path) -> None:
    """Reject sources whose path chain crosses a symlink."""
    for parent in (root, *root.parents):
        if parent.is_symlink():
            raise GofileError("INVALID_INPUT", "Upload plans do not follow symlinks")


def _scan_upload_tree(
    root: Path,
    root_stat: os.stat_result,
    *,
    include: Optional[str],
    exclude: Optional[str],
    min_size: int,
    max_size: Optional[int],
    max_files: int,
    max_entries: int,
    max_depth: int,
) -> tuple[list[_PlannedFile], list[str], set[str], int]:
    """Walk the source tree under the entry/depth bounds; return plan fragments."""
    files: list[_PlannedFile] = []
    directories: list[str] = []
    empty_source_dirs: set[str] = set()
    pending: list[tuple[Path, tuple[str, ...], os.stat_result]] = [(root, (), root_stat)]
    scanned = 0
    while pending:
        path, parts, metadata = pending.pop()
        scanned += 1
        if stat.S_ISLNK(metadata.st_mode):
            raise GofileError("INVALID_INPUT", "Upload plans do not follow symlinks")
        if stat.S_ISDIR(metadata.st_mode):
            if len(parts) > max_depth:
                raise GofileError("INVALID_INPUT", "Upload scan exceeds depth limit")
            dir_rel = "/".join(parts)
            if parts:
                directories.append(dir_rel)
            children: list[tuple[Path, tuple[str, ...], os.stat_result]] = []
            with os.scandir(path) as entries:
                for entry in entries:
                    if scanned + len(pending) + len(children) >= max_entries:
                        raise GofileError("INVALID_INPUT", "Upload scan exceeds entry limit")
                    name = component(entry.name)
                    children.append(
                        (Path(entry.path), (*parts, name), entry.stat(follow_symlinks=False))
                    )
            if parts and not children:
                empty_source_dirs.add(dir_rel)
            pending.extend(sorted(children, key=lambda item: item[1], reverse=True))
        elif stat.S_ISREG(metadata.st_mode):
            relative = parts or (component(path.name),)
            item: dict[str, object] = {
                "name": relative[-1],
                "_parts": list(relative[:-1]),
                "size": metadata.st_size,
            }
            if select_files(
                [item], include=include, exclude=exclude, min_size=min_size, max_size=max_size
            ):
                files.append(
                    {
                        "ok": True,
                        "planned": True,
                        "name": relative[-1],
                        "path": "/".join(relative),
                        "file": "/".join(relative),
                        "size": metadata.st_size,
                        "source_identity": {
                            "device": metadata.st_dev,
                            "inode": metadata.st_ino,
                            "mtime_ns": metadata.st_mtime_ns,
                            "ctime_ns": metadata.st_ctime_ns,
                        },
                    }
                )
                if len(files) > max_files:
                    raise GofileError("INVALID_INPUT", "Selection exceeds --max-files")
        else:
            raise GofileError("INVALID_INPUT", "Upload source contains a special file")
    return files, directories, empty_source_dirs, scanned


def plan_upload(
    source: Union[str, os.PathLike[str]],
    *,
    recursive: bool = False,
    include: Optional[str] = None,
    exclude: Optional[str] = None,
    min_size: int = 0,
    max_size: Optional[int] = None,
    max_files: int = DEFAULT_MAX_PLAN_FILES,
    max_entries: int = DEFAULT_MAX_PLAN_ENTRIES,
    max_depth: int = DEFAULT_MAX_PLAN_DEPTH,
) -> UploadPlan:
    """Inspect local names and stats only; reject symlinks and special files.

    Bounds apply while scanning, including excluded entries. Empty source directories are preserved,
    while directories emptied solely by selection filters are pruned. Paths in the result are
    relative and portable.
    """
    select_files([], min_size=min_size, max_size=max_size, max_files=max_files)
    if (
        not _valid_integer_limit(max_entries, 1)
        or not _valid_integer_limit(max_depth, 0)
        or not source
    ):
        raise GofileError("INVALID_INPUT", "Invalid upload planning limits or source")
    filtered = any((include is not None, exclude is not None, min_size != 0, max_size is not None))
    root = Path(source).absolute()
    _assert_no_symlink_ancestors(root)
    try:
        root_stat = root.lstat()
        is_directory = stat.S_ISDIR(root_stat.st_mode)
        if is_directory and not recursive:
            raise GofileError("INVALID_INPUT", "Directory planning requires --recursive")
        files, directories, empty_source_dirs, scanned = _scan_upload_tree(
            root,
            root_stat,
            include=include,
            exclude=exclude,
            min_size=min_size,
            max_size=max_size,
            max_files=max_files,
            max_entries=max_entries,
            max_depth=max_depth,
        )
    except OSError:
        raise GofileError("INVALID_INPUT", "Cannot inspect upload source") from None
    files.sort(key=lambda item: item["path"])
    final_dirs = _prune_filtered_directories(directories, empty_source_dirs, files, filtered)
    return {
        "planned": True,
        "operation": "upload",
        "files": files,
        "directories": final_dirs,
        "total": len(files),
        "total_bytes": sum(item["size"] for item in files),
        "scanned_entries": scanned,
        "failed": 0,
    }
