"""Read-only source descriptors, anchored against POSIX path-prefix replacement."""

import hashlib
import os
import stat
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import ANCHORED


def identity(stream: BinaryIO) -> dict[str, int]:
    """Return the device, inode, size, and timestamps that identify an open source."""
    info = os.fstat(stream.fileno())
    return {
        "device": info.st_dev,
        "inode": info.st_ino,
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
        "ctime_ns": info.st_ctime_ns,
    }


@contextmanager
def open_source(path: Union[str, os.PathLike[str]]) -> Iterator[BinaryIO]:
    """Never truncate a source; portable fallback is weaker than POSIX dirfd.

    The source and its parent directory are opened without following symlinks. Ancestors
    above the parent directory are resolved once, because system layouts put symlinks
    there (macOS `/var` and `/tmp`); every component of the resolved prefix is still
    opened without following, so a later swap fails instead of redirecting the open.
    """
    path = Path(path).absolute()
    with ExitStack() as stack:
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if ANCHORED:
                prefix = Path(os.path.realpath(path.parent.parent))
                parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
                stack.callback(os.close, parent)
                for part in (*prefix.parts[1:], path.parent.name or "."):
                    parent = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
                    )
                    stack.callback(os.close, parent)
                fd = os.open(path.name, flags, dir_fd=parent)
            else:
                if path.is_symlink() or path.parent.is_symlink():
                    raise GofileError("UNSAFE_PATH", "Source symlinks are not allowed")
                fd = os.open(path, flags)
            stack.callback(os.close, fd)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise GofileError("INVALID_INPUT", "Upload source must be a regular file")
            stream = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
        except OSError:
            raise GofileError("UNSAFE_PATH", "Cannot safely open upload source") from None
        yield stream


PARALLEL_HASH_MIN_BYTES = 8 * 1024 * 1024
_HASH_CHUNK_BYTES = 1 << 20


def _digest_fd(
    fd: int, factory: Callable[[], Any], end: float, remaining: Callable[[float], object]
) -> str:
    """Digest one descriptor with positional reads so two digests can run concurrently."""
    digest: Any = factory()
    offset = 0
    while True:
        chunk = os.pread(fd, _HASH_CHUNK_BYTES, offset)
        if not chunk:
            return str(digest.hexdigest())
        remaining(end)
        digest.update(chunk)
        offset += len(chunk)


def hashes(stream: BinaryIO, end: float, remaining: Callable[[float], object]) -> dict[str, str]:
    """Hash the open descriptor, not a reopened pathname.

    Each read is bounded and the deadline is checked. Both digests are always computed; large
    regular files hash SHA-256 and MD5 on two threads with positional reads (`hashlib` releases the
    GIL), about 1.6x faster than one pass on a single core.
    """
    stream.seek(0)
    try:
        fd: Optional[int] = stream.fileno()
        size = os.fstat(fd).st_size if fd is not None else 0
    except (AttributeError, OSError, ValueError):
        fd, size = None, 0
    if fd is not None and size >= PARALLEL_HASH_MIN_BYTES and hasattr(os, "pread"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            sha_future = pool.submit(_digest_fd, fd, hashlib.sha256, end, remaining)
            md5_future = pool.submit(
                _digest_fd, fd, lambda: hashlib.md5(usedforsecurity=False), end, remaining
            )
            result = {"sha256": sha_future.result(), "md5": md5_future.result()}
        stream.seek(0)
        return result
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    for chunk in iter(lambda: stream.read(_HASH_CHUNK_BYTES), b""):
        remaining(end)
        sha.update(chunk)
        md5.update(chunk)
    stream.seek(0)
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest()}


def unchanged(stream: BinaryIO, expected: Mapping[str, int]) -> None:
    """Raise `INTEGRITY_ERROR` unless the source still matches its earlier identity."""
    if identity(stream) != expected:
        raise GofileError(
            "INTEGRITY_ERROR", "Upload source changed; remote completion may be unknown"
        )
