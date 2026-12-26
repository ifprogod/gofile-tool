"""Per-destination runtime lock files and idle lock cleanup."""

import contextlib
import hashlib
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file

ANCHORED = os.name == "posix" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd


def _runtime_lock_dir_fd() -> Optional[int]:
    """Open a private per-UID lock directory outside user download folders."""
    if not ANCHORED:
        return None
    uid = os.getuid()
    base = Path(tempfile.gettempdir()) / f"gft-locks-{uid}"
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(base, 0o700)
        fd = os.open(
            base,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or (info.st_mode & 0o077):
            os.close(fd)
            return None
        return fd
    except OSError:
        return None


def _open_runtime_lock(dir_info: os.stat_result, leaf_name: str) -> Optional[int]:
    """Open a zero-litter advisory lock keyed by (parent st_dev, parent st_ino, leaf_name)."""
    lock_dir_fd = _runtime_lock_dir_fd()
    if lock_dir_fd is None:
        return None
    try:
        digest = hashlib.sha256(leaf_name.encode()).hexdigest()[:24]
        key_name = f"{dir_info.st_dev:x}-{dir_info.st_ino:x}-{digest}.lock"
        fd = os.open(
            key_name,
            os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
            0o600,
            dir_fd=lock_dir_fd,
        )
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            os.close(fd)
            return None
        return fd
    except OSError:
        return None
    finally:
        with contextlib.suppress(OSError):
            os.close(lock_dir_fd)


def clean_idle_locks(
    target: Optional[Union[str, os.PathLike[str]]] = None, *, apply: bool = True
) -> dict[str, Any]:
    """Preview or prune unheld runtime and legacy lock files under `target`."""
    if target is not None and (Path(target).is_symlink() or not Path(target).is_dir()):
        # A typo in the target would otherwise sweep only the runtime lock directory and
        # report success, which reads as "the directory you named was cleaned".
        raise GofileError("NOT_FOUND", f"Lock directory not found: {target}")
    candidates: list[Path] = []
    if ANCHORED:
        runtime_dir = Path(tempfile.gettempdir()) / f"gft-locks-{os.getuid()}"
        if runtime_dir.is_dir() and not runtime_dir.is_symlink():
            candidates.extend(sorted(runtime_dir.glob("*.lock")))
    if target is not None:
        candidates.extend(sorted(Path(target).rglob(".gft-lock-*")))
    removed: list[str] = []
    would_remove: list[str] = []
    busy = 0
    for item in candidates:
        if item.is_symlink() or not item.is_file():
            continue
        try:
            fd = os.open(item, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            continue
        try:
            try:
                lock_file(fd)
            except GofileError:
                busy += 1
                continue
            if apply:
                with contextlib.suppress(OSError):
                    os.unlink(item)
                    removed.append(str(item))
            else:
                would_remove.append(str(item))
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
    return {
        "removed": len(removed),
        "busy": busy,
        "paths": removed,
        "would_remove": would_remove,
        "applied": apply,
    }
