"""Local filesystem storage plugin with traversal and symlink protection."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.storage.base import (
    atomic_publish,
    clean_key,
    regular_source,
    sha256_file,
    temporary_sibling,
)


class LocalStorage:
    """Storage plugin that keeps objects as files under one local root."""

    name = "local"

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str, *, for_write: bool = False) -> Path:
        normalized = clean_key(key)
        candidate = self.root.joinpath(*normalized.split("/"))
        current = self.root
        for part in normalized.split("/")[:-1]:
            current = current / part
            if current.is_symlink():
                raise GofileError("UNSAFE_PATH", f"Storage path contains a symlink: {current}")
            if for_write:
                current.mkdir(exist_ok=True)
        if candidate.is_symlink():
            raise GofileError("UNSAFE_PATH", f"Storage object is a symlink: {candidate}")
        return candidate

    def upload(self, source: Path, key: str) -> dict[str, Any]:
        """Copy `source` to `key` through a temporary file and return its metadata."""
        src = regular_source(source)
        destination = self._path(key, for_write=True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = temporary_sibling(destination)
        try:
            with open(src, "rb") as reader, open(temporary, "xb") as writer:
                for chunk in iter(lambda: reader.read(1 << 20), b""):
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            os.chmod(temporary, 0o600)
            atomic_publish(temporary, destination, overwrite=True)
        finally:
            temporary.unlink(missing_ok=True)
        return {
            "ok": True,
            "key": clean_key(key),
            "size": destination.stat().st_size,
            "sha256": sha256_file(destination),
        }

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        """Copy the object `key` to `destination` through a temporary file."""
        source = self._path(key)
        if not source.is_file():
            raise GofileError("NOT_FOUND", f"Storage object not found: {key}")
        target = Path(destination)
        temporary = temporary_sibling(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(source, "rb") as reader, open(temporary, "xb") as writer:
                for chunk in iter(lambda: reader.read(1 << 20), b""):
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            atomic_publish(temporary, target, overwrite=True)
        finally:
            temporary.unlink(missing_ok=True)
        return {
            "ok": True,
            "key": clean_key(key),
            "path": str(target),
            "sha256": sha256_file(target),
        }

    def list(self, prefix: str = "") -> list[str]:
        """Return every regular-file key below `prefix`, recursively, as full keys."""
        normalized = clean_key(prefix) if prefix else ""
        base = self._path(normalized) if normalized else self.root
        if not base.exists():
            return []
        if base.is_file():
            return [normalized]
        found: list[str] = []
        for directory, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = [name for name in dirnames if not (Path(directory) / name).is_symlink()]
            for filename in filenames:
                path = Path(directory) / filename
                if path.is_symlink():
                    continue
                found.append(path.relative_to(self.root).as_posix())
        return sorted(found)

    def delete(self, key: str) -> None:
        """Delete the object `key`; a directory key is rejected."""
        target = self._path(key)
        if target.is_dir():
            raise GofileError("INVALID_INPUT", f"Storage key is a directory: {key}")
        target.unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        """Report whether `key` names an existing regular file."""
        try:
            return self._path(key).is_file()
        except GofileError:
            return False
