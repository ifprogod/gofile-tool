"""Preview or remove orphaned `gft-download-check-*` directories and stale resume journals.

`tempfile.TemporaryDirectory` cleans up on normal and exceptional exits (a
SIGTERM integration test proves it), so only SIGKILL or a power loss can leave
a directory behind. This command sweeps those orphans: it never follows
symlinks, never recurses, and never touches a directory younger than
`--older-than` so a concurrent check run stays safe. Preview is the default;
deletion requires `--apply`.

The same command prunes stale `pack-upload` resume journals
(`$XDG_STATE_HOME/gofile-tool/gft.pack-resume.<sha256>.jsonl`). They are
append-only, bounded (1 MiB) and keyed by source digest, so one file survives
every interrupted pack forever; `--resume-older-than` (default `30d`, much more
conservative than the temp-directory default) keeps an in-flight run safe. Only
regular files matching the exact prefix/suffix are ever considered: the
telemetry `journal.jsonl`, lock files and symlinks are out of scope by name and
by type.
"""

from __future__ import annotations

import os
import shutil
import stat as stat_module
import tempfile
import time
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.telemetry import state_dir

PREFIX = "gft-download-check-"
DEFAULT_OLDER_THAN = 86400.0  # 24 h

RESUME_PREFIX = "gft.pack-resume."
RESUME_SUFFIX = ".jsonl"
DEFAULT_RESUME_OLDER_THAN = 2592000.0  # 30 d


def _classify(child: Path, now: float, older_than: float) -> str:
    """Return `unsafe`, `recent`, or `candidate` for one listed entry."""
    try:
        info = child.lstat()
    except OSError:
        return "unsafe"  # vanished between listing and inspection
    if not stat_module.S_ISDIR(info.st_mode):
        return "unsafe"  # symlink or regular file: never follow, never delete
    if now - info.st_mtime < older_than:
        return "recent"
    return "candidate"


def _sweep_child(child: Path, verdict: str, apply: bool, result: dict[str, Any]) -> None:
    """Record or perform the action for one classified orphan."""
    if verdict == "unsafe":
        result["skipped_unsafe"] += 1
    elif verdict == "recent":
        result["skipped_recent"] += 1
    elif not apply:
        result["would_remove"].append(str(child))
    else:
        try:
            shutil.rmtree(child)
        except OSError:
            result["failed"].append(str(child))
        else:
            result["paths"].append(str(child))


def cleanup_temp_dirs(
    target: str | os.PathLike[str] | None = None,
    *,
    apply: bool = False,
    older_than: float = DEFAULT_OLDER_THAN,
) -> dict[str, Any]:
    """Preview or prune orphaned download-check temp directories under `target`."""
    if older_than < 0:
        raise GofileError("INVALID_INPUT", "--older-than must not be negative")
    root = Path(target) if target is not None else Path(tempfile.gettempdir())
    if root.is_symlink() or not root.is_dir():
        raise GofileError("INVALID_INPUT", "Cleanup root must be an existing directory")
    now = time.time()
    try:
        children = sorted(root.iterdir())
    except OSError as error:
        raise GofileError("INVALID_INPUT", f"Cannot read cleanup root: {root}") from error
    result: dict[str, Any] = {
        "root": str(root),
        "older_than": older_than,
        "removed": 0,
        "paths": [],
        "would_remove": [],
        "failed": [],
        "skipped_recent": 0,
        "skipped_unsafe": 0,
        "applied": apply,
    }
    for child in children:
        if not child.name.startswith(PREFIX):
            continue
        _sweep_child(child, _classify(child, now, older_than), apply, result)
    result["removed"] = len(result["paths"])
    return result


def _resume_verdict(entry: Path, now: float, older_than: float) -> tuple[str, int]:
    """Return `(verdict, size)` for one state-directory entry."""
    try:
        info = entry.lstat()
    except OSError:
        return "unsafe", 0
    if not stat_module.S_ISREG(info.st_mode):
        return "unsafe", 0
    if not (entry.name.startswith(RESUME_PREFIX) and entry.name.endswith(RESUME_SUFFIX)):
        return "unrelated", 0
    if now - info.st_mtime < older_than:
        return "recent", info.st_size
    return "candidate", info.st_size


def _remove_journal(entry: Path, apply: bool, result: dict[str, Any]) -> None:
    """Record or perform the action for one stale resume journal."""
    if not apply:
        result["would_remove"].append(str(entry))
        return
    try:
        entry.unlink()
    except OSError:
        result["failed"].append(str(entry))
    else:
        result["paths"].append(str(entry))
        result["removed"] += 1


def cleanup_resume_journals(
    state_root: str | os.PathLike[str] | None = None,
    *,
    apply: bool = False,
    older_than: float = DEFAULT_RESUME_OLDER_THAN,
) -> dict[str, Any]:
    """Preview or prune stale `pack-upload` resume journals in the state directory."""
    if older_than < 0:
        raise GofileError("INVALID_INPUT", "--resume-older-than must not be negative")
    root = Path(state_root) if state_root is not None else state_dir()
    result: dict[str, Any] = {
        "root": str(root),
        "older_than": older_than,
        "removed": 0,
        "paths": [],
        "would_remove": [],
        "failed": [],
        "skipped_recent": 0,
        "bytes_reclaimable": 0,
        "applied": apply,
    }
    if root.is_symlink():
        raise GofileError("INVALID_INPUT", "State directory must not be a symlink")
    try:
        entries = sorted(root.iterdir())
    except FileNotFoundError:
        return result
    except OSError as error:
        raise GofileError("INVALID_INPUT", f"Cannot read state directory: {root}") from error
    now = time.time()
    for entry in entries:
        verdict, size = _resume_verdict(entry, now, older_than)
        if verdict == "recent":
            result["skipped_recent"] += 1
        elif verdict == "candidate":
            result["bytes_reclaimable"] += size
            _remove_journal(entry, apply, result)
    return result


def cleanup_all(
    target: str | os.PathLike[str] | None = None,
    *,
    apply: bool = False,
    older_than: float = DEFAULT_OLDER_THAN,
    resume_older_than: float = DEFAULT_RESUME_OLDER_THAN,
) -> dict[str, Any]:
    """Run both sweeps and return one `gft cleanup` envelope."""
    result = cleanup_temp_dirs(target, apply=apply, older_than=older_than)
    journals = cleanup_resume_journals(apply=apply, older_than=resume_older_than)
    result["resume_journals"] = journals
    result["removed"] += journals["removed"]
    return result
