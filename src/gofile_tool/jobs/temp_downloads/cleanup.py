"""Preview or remove orphaned `gft-download-check-*` temporary directories.

`tempfile.TemporaryDirectory` cleans up on normal and exceptional exits (a
SIGTERM integration test proves it), so only SIGKILL or a power loss can leave
a directory behind. This command sweeps those orphans: it never follows
symlinks, never recurses, and never touches a directory younger than
`--older-than` so a concurrent check run stays safe. Preview is the default;
deletion requires `--apply`.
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

PREFIX = "gft-download-check-"
DEFAULT_OLDER_THAN = 86400.0  # 24 h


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
