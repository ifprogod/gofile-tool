"""Extraction and resource-hardening helpers shared by archive paths."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.publish import link_noreplace

# Default budget of one extraction; the tar extractor reuses it as its total byte ceiling.
DEFAULT_MAX_EXTRACTED_BYTES = 64 * 1024**3
DEFAULT_MAX_EXTRACTED_FILES = 1_000_000
SAFE_FILE_MODE = 0o600
SAFE_DIR_MODE = 0o700


class ExtractionBudget:
    """Track total bytes/files and reject archives exceeding explicit limits."""

    def __init__(
        self,
        *,
        max_bytes: int = DEFAULT_MAX_EXTRACTED_BYTES,
        max_files: int = DEFAULT_MAX_EXTRACTED_FILES,
    ) -> None:
        if max_bytes <= 0 or max_files <= 0:
            raise GofileError("INVALID_INPUT", "Extraction limits must be positive")
        self.max_bytes = max_bytes
        self.max_files = max_files
        self.bytes = 0
        self.files = 0

    def reserve(self, size: int, *, count_file: bool = True) -> None:
        """Charge `size` bytes and one file against the budget, or raise on overflow."""
        if size < 0:
            raise GofileError("INVALID_INPUT", "Negative extracted size")
        if count_file:
            self.files += 1
        self.bytes += size
        if self.files > self.max_files:
            raise GofileError(
                "LIMIT_EXCEEDED",
                f"Archive contains more than {self.max_files} files",
            )
        if self.bytes > self.max_bytes:
            raise GofileError(
                "LIMIT_EXCEEDED",
                f"Archive expands beyond {self.max_bytes} bytes",
            )


def clean_member_path(name: str) -> tuple[str, ...]:
    """Return the safe path components of an archive member, or raise `UNSAFE_PATH`."""
    if not name or "\x00" in name or name.startswith(("/", "\\")):
        raise GofileError("UNSAFE_PATH", f"Unsafe archive member path: {name!r}")
    normalized = name.replace("\\", "/")
    parts: list[str] = []
    for part in normalized.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise GofileError("UNSAFE_PATH", f"Archive member traversal: {name!r}")
        parts.append(part)
    if not parts:
        raise GofileError("UNSAFE_PATH", f"Archive member has no name: {name!r}")
    return tuple(parts)


def _open_dirfd(root: Path, parts: Iterable[str]) -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(root, flags)
    try:
        for part in parts:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
    except BaseException:
        os.close(fd)
        raise
    return fd


def extract_regular_file(
    source: BinaryIO,
    root: str | os.PathLike[str],
    member_name: str,
    *,
    budget: ExtractionBudget,
    mode: int = SAFE_FILE_MODE,
) -> Path:
    """Extract one regular member using dirfd traversal and `O_NOFOLLOW`.

    On platforms without `dir_fd`/`O_NOFOLLOW` (notably Windows), the fallback still validates every
    component and refuses existing symlinks.
    """
    parts = clean_member_path(member_name)
    destination_root = Path(root)
    destination_root.mkdir(parents=True, exist_ok=True)
    budget.reserve(0, count_file=True)
    target = destination_root.joinpath(*parts)
    if target.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to overwrite symlink: {target}")
    if os.name == "posix" and hasattr(os, "O_NOFOLLOW"):
        current = destination_root
        for part in parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise GofileError("UNSAFE_PATH", f"Extraction path is a symlink: {current}")
            current.mkdir(mode=SAFE_DIR_MODE, exist_ok=True)
            os.chmod(current, SAFE_DIR_MODE)
        parent_fd = _open_dirfd(destination_root, parts[:-1])
        temporary_name = f".{parts[-1]}.{secrets.token_hex(8)}.part"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        try:
            descriptor = os.open(temporary_name, flags, mode, dir_fd=parent_fd)
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"Cannot stage {target}: {exc}") from None
        try:
            with os.fdopen(descriptor, "wb") as writer:
                while True:
                    chunk = source.read(1 << 20)
                    if not chunk:
                        break
                    budget.reserve(len(chunk), count_file=False)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
                os.fchmod(writer.fileno(), mode)
            try:
                link_noreplace(
                    temporary_name,
                    parts[-1],
                    src_dir_fd=parent_fd,
                    dst_dir_fd=parent_fd,
                )
            except FileExistsError:
                raise GofileError(
                    "COLLISION", f"Extracted member already exists: {target}"
                ) from None
            except OSError as exc:
                raise GofileError("FILESYSTEM_ERROR", f"Cannot publish {target}: {exc}") from None
        finally:
            with contextlib.suppress(OSError):
                os.unlink(temporary_name, dir_fd=parent_fd)
            os.close(parent_fd)
        return target
    parent = target.parent
    # Lexical Path.parents always reaches destination_root.parent; the break
    # prevents inspecting shared ancestors above the extraction root.
    for directory in (parent, *parent.parents):  # pragma: no branch
        if directory == destination_root.parent:
            break
        if directory.is_symlink():
            raise GofileError("UNSAFE_PATH", f"Extraction path is a symlink: {directory}")
    parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(8)}.part")
    try:
        with open(temporary, "xb") as writer:
            while True:
                chunk = source.read(1 << 20)
                if not chunk:
                    break
                budget.reserve(len(chunk), count_file=False)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        os.chmod(temporary, mode)
        try:
            link_noreplace(temporary, target)
        except FileExistsError:
            raise GofileError("COLLISION", f"Extracted member already exists: {target}") from None
        except OSError as exc:
            raise GofileError("FILESYSTEM_ERROR", f"Cannot publish {target}: {exc}") from None
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
    return target


def safe_permissions(root: str | os.PathLike[str]) -> dict[str, int]:
    """Normalize regular files to 0600 and directories to 0700."""
    base = Path(root)
    changed_files = 0
    changed_dirs = 0
    for path in base.rglob("*"):
        if path.is_symlink():
            continue
        if path.is_dir():
            if stat.S_IMODE(path.stat().st_mode) != SAFE_DIR_MODE:
                os.chmod(path, SAFE_DIR_MODE)
                changed_dirs += 1
        elif path.is_file():
            if stat.S_IMODE(path.stat().st_mode) != SAFE_FILE_MODE:
                os.chmod(path, SAFE_FILE_MODE)
                changed_files += 1
    return {"files": changed_files, "directories": changed_dirs}
