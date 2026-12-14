"""Storage-plugin contract and portable object-key validation."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, runtime_checkable

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.publish import link_noreplace


@runtime_checkable
class StoragePlugin(Protocol):
    """Minimal object-storage surface used by backup and restore-drill jobs.

    `list(prefix)` returns every object key below `prefix`, recursively, as full keys relative to
    the storage root: never bare basenames, never the prefix collection itself, and never keys that
    merely share a name prefix such as `nightly2/...` for `nightly`. Retention pruning deletes
    exactly the keys `list()` returns.
    """

    name: str

    def upload(self, source: Path, key: str) -> dict[str, Any]:
        """Store the file at `source` under `key` and return its metadata."""
        ...

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        """Fetch the object `key` into `destination` and return its metadata."""
        ...

    def list(self, prefix: str = "") -> list[str]:
        """Return every object key below `prefix`, recursively, as full keys."""
        ...

    def delete(self, key: str) -> None:
        """Delete the object `key`."""
        ...

    def exists(self, key: str) -> bool:
        """Report whether the object `key` exists."""
        ...


def clean_key(key: str) -> str:
    """Return a normalized relative POSIX key, rejecting traversal and ambiguity."""
    if not isinstance(key, str) or not key or "\x00" in key or key.startswith(("/", "\\")):
        raise GofileError("INVALID_INPUT", f"Unsafe storage key rejected: {key!r}")
    pure = PurePosixPath(key.replace("\\", "/"))
    parts: list[str] = []
    for part in pure.parts:
        if part == "..":
            raise GofileError("INVALID_INPUT", f"Storage key traversal rejected: {key!r}")
        parts.append(part)
    if not parts:
        raise GofileError("INVALID_INPUT", "Storage key must name an object")
    return "/".join(parts)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of the file at `path`."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def temporary_sibling(destination: Path) -> Path:
    """Return an unpredictable sibling path for staging a download.

    A fixed `.<name>.<backend>.part` name lets anyone who can write the destination
    directory pre-plant a symlink and have the object written through it.
    """
    return destination.with_name(f".{destination.name}.{secrets.token_hex(8)}.part")


def regular_source(source: Path) -> Path:
    """Reject missing, non-regular, and symlinked upload sources."""
    src = Path(source)
    if src.is_symlink() or not src.is_file():
        raise GofileError("INVALID_INPUT", f"Storage upload source is not a regular file: {src}")
    return src


def atomic_publish(temporary: Path, destination: Path, *, overwrite: bool = False) -> None:
    """Publish a fully written temporary file without following a symlink leaf."""
    if destination.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace symbolic link: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if overwrite:
        os.replace(temporary, destination)
        return
    try:
        link_noreplace(temporary, destination)
    except FileExistsError:
        raise GofileError("COLLISION", f"Destination already exists: {destination}") from None
    with contextlib.suppress(FileNotFoundError):
        temporary.unlink()
