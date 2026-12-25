"""Tar member validation, extraction limits, and platform capabilities."""

import os
from pathlib import Path, PurePosixPath

from gofile_tool.errors import GofileError
from gofile_tool.extraction_hardening import DEFAULT_MAX_EXTRACTED_BYTES
from gofile_tool.filesystem.paths import component


def _safe_tar_member_rel(name: str) -> Path:
    if not name or "\0" in name or name.startswith("/") or name.startswith("\\"):
        raise GofileError("INVALID_INPUT", f"Unsafe tar member path rejected: {name!r}")
    posix = PurePosixPath(name)
    parts: list[str] = []
    for part in posix.parts:
        if part == "..":
            raise GofileError("INVALID_INPUT", f"Tar path traversal rejected: {name!r}")
        parts.append(component(part))
    if not parts:
        raise GofileError("INVALID_INPUT", f"Empty tar member path rejected: {name!r}")
    return Path(*parts)


def _safe_extracted_mode(mode: int, *, directory: bool = False) -> int:
    """Owner-only file modes; preserve execute intent without setuid/setgid bits."""
    if directory:
        return 0o700
    return 0o700 if mode & 0o111 else 0o600


DEFAULT_MAX_MEMBERS = 100_000


# The tar extractor shares the default total extraction budget of `hardening`.
DEFAULT_MAX_TOTAL_BYTES = DEFAULT_MAX_EXTRACTED_BYTES


DEFAULT_MAX_MEMBER_BYTES = 16 * 1024**3


# Publication goes through `link_noreplace`, so hard links are optional: a build without `os.link`
# (Termux on Android) reserves the name and moves the file instead.
_LINK = getattr(os, "link", None)

_DIRFD_SUPPORTED = (
    os.open in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
    and os.rename in os.supports_dir_fd
    and (_LINK is None or _LINK in os.supports_dir_fd)
)
