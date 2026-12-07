"""Anchored filesystem operations and per-destination process locks.

POSIX directory descriptors prevent path-prefix swaps from redirecting I/O.
Leaf descriptors reject symlinks, non-regular files and hardlinks before truncation.
On Windows the private-directory policy and lstat checks are a weaker fallback;
it is NOT represented as POSIX-equivalent protection against local path races.
"""

import contextlib
import errno
import hashlib
import json
import os
import stat
import tempfile
import uuid
from pathlib import Path
from typing import IO, Any, BinaryIO, Literal, Mapping, Optional, Union, overload

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file
from gofile_tool.filesystem.paths import safe_destination

ANCHORED = os.name == "posix" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd


def _runtime_lock_dir_fd() -> Optional[int]:
    """Open a private per-UID lock directory outside user download folders."""
    if not ANCHORED:
        return None
    uid = getattr(os, "getuid")()
    base = Path(tempfile.gettempdir()) / f"gft-locks-{uid}"
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(base, 0o700)
        fd = os.open(
            base,
            os.O_RDONLY | getattr(os, "O_DIRECTORY") | getattr(os, "O_NOFOLLOW"),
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


def clean_idle_locks(target: Optional[Union[str, os.PathLike[str]]] = None) -> dict[str, Any]:
    """Prune unheld runtime lock files and any legacy `.gft-lock-*` files under `target`."""
    candidates: list[Path] = []
    if ANCHORED:
        runtime_dir = Path(tempfile.gettempdir()) / f"gft-locks-{getattr(os, 'getuid')()}"
        if runtime_dir.is_dir() and not runtime_dir.is_symlink():
            candidates.extend(sorted(runtime_dir.glob("*.lock")))
    if target is not None:
        root = Path(target)
        if root.is_dir() and not root.is_symlink():
            candidates.extend(sorted(root.rglob(".gft-lock-*")))
    removed: list[str] = []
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
            with contextlib.suppress(OSError):
                os.unlink(item)
                removed.append(str(item))
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
    return {"removed": len(removed), "busy": busy, "paths": removed}


def _close_failed_setup(fd: int) -> None:
    # Preserve the setup failure and do not retry a close with uncertain ownership.
    with contextlib.suppress(OSError):
        os.close(fd)


def _validate_mode(mode: object) -> None:
    # Match fdopen's mode grammar before acquiring a descriptor. Invalid modes
    # are rejected by fdopen before it takes ownership of that descriptor.
    if not isinstance(mode, str):
        raise TypeError(f"invalid mode: {mode!r}")
    modes = set(mode)
    if modes - set("axrwb+t") or len(mode) != len(modes):
        raise ValueError(f"invalid mode: {mode!r}")
    if "b" in modes and "t" in modes:
        raise ValueError("can't have text and binary mode at once")
    if sum(letter in modes for letter in "axrw") != 1:
        raise ValueError("must have exactly one of create/read/write/append mode")


class SafeStore:
    def __init__(self, root: Union[str, os.PathLike[str]], metadata: Mapping[str, Any]) -> None:
        self.path = safe_destination(root, metadata)
        self.parent = self.path.parent
        self.name = self.path.name
        self.dir_fd: Optional[int] = None
        self.lock_fd: Optional[int] = None
        self.lock_name = ".gft-lock-" + hashlib.sha256(self.name.encode()).hexdigest()[:24]

    def __enter__(self) -> "SafeStore":
        try:
            if ANCHORED:
                # These POSIX attributes are omitted from Windows typeshed stubs.
                fd = os.open("/", os.O_RDONLY | getattr(os, "O_DIRECTORY"))
                try:
                    for part in self.parent.absolute().parts[1:]:
                        with contextlib.suppress(FileExistsError):
                            os.mkdir(part, mode=0o700, dir_fd=fd)
                        new = os.open(
                            part,
                            os.O_RDONLY | getattr(os, "O_DIRECTORY") | getattr(os, "O_NOFOLLOW"),
                            dir_fd=fd,
                        )
                        # Adopt the new descriptor before closing the previous
                        # one: a failed close must not be retried, and the new
                        # descriptor must still be released on error.
                        previous = fd
                        fd = new
                        os.close(previous)
                    info = os.fstat(fd)
                    if info.st_uid != getattr(os, "getuid")() or info.st_mode & 0o022:
                        raise GofileError(
                            "UNSAFE_PATH",
                            "Download directory must be owned by this user and not group/world writable",
                        )
                except BaseException:
                    _close_failed_setup(fd)
                    raise
                self.dir_fd = fd
                self.lock_fd = _open_runtime_lock(info, self.name)
            else:
                self.parent.mkdir(parents=True, exist_ok=True)
                safe_destination(self.parent, {"name": self.name})
            if self.lock_fd is None:
                self.lock_fd = self._open_fd(self.lock_name, os.O_RDWR | os.O_CREAT)
            lock_file(self.lock_fd)
            return self
        except BaseException:
            # The initialization failure remains authoritative; failed
            # close ownership is uncertain and must not be retried.
            with contextlib.suppress(OSError):
                self.close()
            raise

    def close(self) -> None:
        # A failed close may already have released the descriptor. Clear our
        # ownership before attempting it, never retry it, and still attempt to
        # release the other descriptor. Preserve the first close failure.
        descriptors = (self.lock_fd, self.dir_fd)
        self.lock_fd = self.dir_fd = None
        failure: Optional[OSError] = None
        for fd in descriptors:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError as error:
                    if failure is None:
                        failure = error
        if failure is not None:
            raise failure

    def __exit__(self, *args: object) -> None:
        try:
            self.close()
        except OSError:
            # Preserve an exception already propagating from the with-body.
            # With no primary error, callers must still see the close failure.
            if not args or args[0] is None:
                raise

    def _target(self, name: str) -> str:
        return name if self.dir_fd is not None else str(self.parent / name)

    def _kwargs(self) -> dict[str, int]:
        return {"dir_fd": self.dir_fd} if self.dir_fd is not None else {}

    def _open_fd(self, name: str, flags: int) -> int:
        if self.dir_fd is None:
            path = self.parent / name
            if path.is_symlink():
                raise GofileError("UNSAFE_PATH", "Symlink leaf rejected")
        try:
            fd = os.open(
                self._target(name),
                flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                0o600,
                **self._kwargs(),
            )
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO):
                # A nonblocking write-only FIFO may fail before fstat can reject it.
                raise GofileError("UNSAFE_PATH", "Symlink or unsafe path rejected") from None
            raise
        try:
            info = os.fstat(fd)
        except BaseException:
            _close_failed_setup(fd)
            raise
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            os.close(fd)
            raise GofileError(
                "UNSAFE_PATH", "Only regular, non-hardlinked output files are allowed"
            )
        return fd

    @overload
    def open(self, suffix: str = "", mode: Literal["rb", "wb", "ab"] = "rb") -> BinaryIO: ...

    @overload
    def open(self, suffix: str = "", mode: str = "rb") -> IO[Any]: ...

    def open(self, suffix: str = "", mode: str = "rb") -> IO[Any]:
        _validate_mode(mode)
        name = self.name + suffix
        flags = os.O_RDWR if "+" in mode else os.O_RDONLY if "r" in mode else os.O_WRONLY
        if "r" not in mode:
            flags |= os.O_CREAT
        if "x" in mode:
            flags |= os.O_EXCL
        if "a" in mode:
            flags |= os.O_APPEND
        fd = self._open_fd(name, flags)
        try:
            # Never pass O_TRUNC before _open_fd validates the leaf identity.
            if "w" in mode:
                os.ftruncate(fd, 0)
            if "a" in mode:
                os.lseek(fd, 0, os.SEEK_END)
        except BaseException:
            _close_failed_setup(fd)
            raise
        return os.fdopen(fd, mode)

    def open_rw_fd(self, suffix: str = ".part") -> int:
        """Open a guarded read-write file descriptor suitable for concurrent `os.pwrite`."""
        return self._open_fd(self.name + suffix, os.O_RDWR | os.O_CREAT)

    def size(self, suffix: str = "") -> Optional[int]:
        try:
            with self.open(suffix) as f:
                return os.fstat(f.fileno()).st_size
        except FileNotFoundError:
            return None

    def remove(self, suffix: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._target(self.name + suffix), **self._kwargs())

    def read_manifest(self) -> Any:
        try:
            with self.open(".part.json") as f:
                return json.load(f)
        except (FileNotFoundError, ValueError, RecursionError):
            return None

    def write_manifest(self, data: object) -> None:
        name = self.name + ".manifest-" + uuid.uuid4().hex
        fd = self._open_fd(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            if self.dir_fd is not None:
                os.replace(
                    name, self.name + ".part.json", src_dir_fd=self.dir_fd, dst_dir_fd=self.dir_fd
                )
                os.fsync(self.dir_fd)
            else:
                os.replace(self.parent / name, self.parent / (self.name + ".part.json"))
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self._target(name), **self._kwargs())

    def commit(self) -> None:
        # Hard-link publication is atomic and refuses an already existing destination.
        try:
            if self.dir_fd is not None:
                os.link(
                    self.name + ".part",
                    self.name,
                    src_dir_fd=self.dir_fd,
                    dst_dir_fd=self.dir_fd,
                    follow_symlinks=False,
                )
            else:
                os.link(self.parent / (self.name + ".part"), self.path, follow_symlinks=False)
        except FileExistsError:
            raise GofileError("COLLISION", "Destination appeared during download") from None
        self.remove(".part")
        self.remove(".part.json")
        if self.dir_fd is not None:
            os.fsync(self.dir_fd)
