"""SFTP storage plugin with explicit host-key verification."""

from __future__ import annotations

import errno
import importlib
import shutil
import stat
from functools import partial
from pathlib import Path
from typing import Any, Callable

from gofile_tool.errors import GofileError
from gofile_tool.storage.base import (
    atomic_publish,
    clean_key,
    regular_source,
    sha256_file,
    temporary_sibling,
)


def _missing(exc: OSError) -> bool:
    """Only "no such file/directory" means absent; a reset connection is a failure."""
    return exc.errno in (errno.ENOENT, errno.ENOTDIR)


class SFTPStorage:
    """Storage plugin backed by one SFTP account and verified host key."""

    name = "sftp"

    def __init__(
        self,
        host: str,
        *,
        port: int = 22,
        username: str,
        password: str | None = None,
        key_filename: str | None = None,
        host_key_fingerprint: str | None = None,
        allow_unknown_host: bool = False,
        sftp_client: Any | None = None,
    ) -> None:
        if not host or not username:
            raise GofileError("INVALID_INPUT", "SFTP host and username are required")
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.key_filename = key_filename
        self.host_key_fingerprint = host_key_fingerprint
        self.allow_unknown_host = allow_unknown_host
        self._sftp = sftp_client
        self._transport: Any | None = None

    def _client(self) -> Any:
        if self._sftp is not None:
            return self._sftp
        if not self.host_key_fingerprint and not self.allow_unknown_host:
            raise GofileError(
                "AUTH_REQUIRED",
                "SFTP requires host_key_fingerprint; set allow_unknown_host=True only "
                "after independently verifying the host",
            )
        try:
            paramiko = importlib.import_module("paramiko")
        except ImportError:
            raise GofileError(
                "INVALID_INPUT", "SFTP storage requires `pip install paramiko`"
            ) from None
        transport = paramiko.Transport((self.host, self.port))
        try:
            if self.host_key_fingerprint:
                key = transport.get_remote_server_key()
                actual = key.get_fingerprint().hex() if hasattr(key, "get_fingerprint") else ""
                if actual.replace(":", "") != self.host_key_fingerprint.replace(":", ""):
                    raise GofileError("AUTH_REQUIRED", "SFTP host key fingerprint mismatch")
            pkey = None
            if self.key_filename:
                pkey = paramiko.Ed25519Key.from_private_key_file(self.key_filename)
            transport.connect(username=self.username, password=self.password, pkey=pkey)
            self._sftp = paramiko.SFTPClient.from_transport(transport)
        except BaseException:
            # Never leave a half-open transport behind a refused host key or failed login.
            transport.close()
            raise
        self._transport = transport
        return self._sftp

    def close(self) -> None:
        """Close the paramiko transport opened here; an injected client stays caller-owned."""
        transport, self._transport = self._transport, None
        if transport is None:
            return
        self._sftp = None
        transport.close()

    @staticmethod
    def _call(action: str, operation: Callable[[], Any]) -> Any:
        try:
            return operation()
        except GofileError:
            raise
        except Exception as exc:
            raise GofileError("NETWORK_ERROR", f"SFTP {action} failed") from exc

    def _stat(self, key: str) -> Any | None:
        """Return attributes for `key`, or `None` when the server reports it missing."""
        try:
            return self._client().stat(key)
        except OSError as exc:
            if _missing(exc):
                return None
            raise GofileError("NETWORK_ERROR", "SFTP stat failed") from exc

    def _listdir(self, path: str) -> list[Any] | None:
        """List one directory level, or `None` when `path` is not a directory."""
        try:
            entries: list[Any] = self._client().listdir_attr(path)
        except OSError as exc:
            if _missing(exc):
                return None
            raise GofileError("NETWORK_ERROR", "SFTP list failed") from exc
        return entries

    def upload(self, source: Path, key: str) -> dict[str, Any]:
        """Upload `source` to `key` and return its metadata."""
        src = regular_source(source)
        normalized = clean_key(key)
        self._call("upload", lambda: self._client().put(str(src), normalized))
        return {
            "ok": True,
            "key": normalized,
            "size": src.stat().st_size,
            "sha256": sha256_file(src),
        }

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        """Download `key` to `destination` through a temporary sibling."""
        normalized = clean_key(key)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = temporary_sibling(target)
        try:
            self._call("download", lambda: self._client().get(normalized, str(temporary)))
            if temporary.is_symlink() or not temporary.is_file():
                raise GofileError(
                    "UNSAFE_PATH", f"Refusing to publish a non-regular download: {temporary}"
                )
            atomic_publish(temporary, target, overwrite=True)
        finally:
            # `unlink` cannot remove a directory a broken client may have created.
            if temporary.is_symlink() or not temporary.is_dir():
                temporary.unlink(missing_ok=True)
            else:
                shutil.rmtree(temporary, ignore_errors=True)
        return {"ok": True, "key": normalized, "path": str(target), "sha256": sha256_file(target)}

    def list(self, prefix: str = "") -> list[str]:
        """Return every regular-file key below `prefix`, recursively, as full keys.

        One directory level is not enough: nested objects would never be pruned and
        a subdirectory returned as a key would make retention call `remove()` on it.
        """
        normalized = clean_key(prefix) if prefix else ""
        if normalized:
            attributes = self._call("stat", lambda: self._stat(normalized))
            if attributes is not None and stat.S_ISREG(getattr(attributes, "st_mode", 0)):
                return [normalized]
        found: list[str] = []
        seen: set[str] = set()
        queue: list[str] = [normalized or "."]
        while queue:
            current = queue.pop(0)
            entries = self._call("list", partial(self._listdir, current))
            if entries is None:
                continue  # a missing prefix, or a directory removed mid-walk, lists as empty
            for entry in entries:
                name = str(entry.filename)
                if name in (".", ".."):
                    continue
                key = name if current == "." else f"{current}/{name}"
                if key in seen:
                    continue
                seen.add(key)
                mode = getattr(entry, "st_mode", None)
                if mode is None:
                    found.append(key)  # minimal clients report names only
                elif stat.S_ISDIR(mode):
                    queue.append(key)
                elif stat.S_ISREG(mode):
                    found.append(key)
                # symlinks, sockets and devices are not storage objects
        return sorted(found)

    def delete(self, key: str) -> None:
        """Delete the remote object `key`."""
        normalized = clean_key(key)
        self._call("delete", lambda: self._client().remove(normalized))

    def exists(self, key: str) -> bool:
        """Report whether `key` exists; only a missing object returns `False`."""
        normalized = clean_key(key)
        try:
            self._client().stat(normalized)
        except OSError as exc:
            if _missing(exc):
                return False
            raise GofileError("NETWORK_ERROR", "SFTP stat failed") from exc
        except GofileError:
            raise
        except Exception as exc:
            # A dropped session or refused channel is not a missing object.
            raise GofileError("NETWORK_ERROR", "SFTP stat failed") from exc
        return True
