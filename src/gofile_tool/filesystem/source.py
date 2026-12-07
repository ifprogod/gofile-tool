"""Read-only source descriptors, anchored against POSIX path-prefix replacement."""

import hashlib
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO, Callable, Iterator, Mapping, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import ANCHORED


def identity(stream: BinaryIO) -> dict[str, int]:
    info = os.fstat(stream.fileno())
    return dict(
        device=info.st_dev,
        inode=info.st_ino,
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
        ctime_ns=info.st_ctime_ns,
    )


@contextmanager
def open_source(path: Union[str, os.PathLike[str]]) -> Iterator[BinaryIO]:
    """Never truncate a source; portable fallback is weaker than POSIX dirfd."""
    path = Path(path).absolute()
    with ExitStack() as stack:
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if ANCHORED:
                parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
                stack.callback(os.close, parent)
                for part in path.parts[1:-1]:
                    parent = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
                    )
                    stack.callback(os.close, parent)
                fd = os.open(path.name, flags, dir_fd=parent)
            else:
                if any(p.is_symlink() for p in (path, *path.parents)):
                    raise GofileError("UNSAFE_PATH", "Source symlinks are not allowed")
                fd = os.open(path, flags)
            stack.callback(os.close, fd)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise GofileError("INVALID_INPUT", "Upload source must be a regular file")
            stream = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
        except OSError:
            raise GofileError("UNSAFE_PATH", "Cannot safely open upload source") from None
        yield stream


def hashes(stream: BinaryIO, end: float, remaining: Callable[[float], object]) -> dict[str, str]:
    """Hash the descriptor, not a reopened pathname; bound each read and check time."""
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    stream.seek(0)
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        remaining(end)
        sha.update(chunk)
        md5.update(chunk)
    stream.seek(0)
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest()}


def unchanged(stream: BinaryIO, expected: Mapping[str, int]) -> None:
    if identity(stream) != expected:
        raise GofileError(
            "INTEGRITY_ERROR", "Upload source changed; remote completion may be unknown"
        )
