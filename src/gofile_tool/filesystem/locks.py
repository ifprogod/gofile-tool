"""Use cross-platform advisory locks; let SafeStore manage inode lifetime."""

import os
from typing import Optional, Protocol, cast

from gofile_tool.errors import GofileError


class _PosixLocking(Protocol):
    LOCK_EX: int
    LOCK_NB: int

    def flock(self, fd: int, operation: int) -> None:
        """Apply an advisory lock operation to `fd`."""
        ...


class _WindowsLocking(Protocol):
    LK_NBLCK: int

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        """Apply a byte-range lock operation to `fd`."""
        ...


# A non-blocking flock can fail transiently on networked/FUSE filesystems
# (stale lease state, attribute-cache races) even when no live writer holds
# the file. Retry briefly before declaring the destination BUSY: real
# contention still fails within the budget, transient false negatives recover.
_FLOCK_ATTEMPTS = 5
_FLOCK_RETRY_DELAY_S = 0.02


def lock_file(fd: int, platform: Optional[str] = None) -> None:
    """Take a non-blocking exclusive lock on `fd` or raise `BUSY`."""
    platform = platform or os.name
    if platform == "posix":
        import fcntl
        import time

        # Treat the cast as a static bridge because Windows type stubs omit POSIX flock.
        posix_locking = cast(_PosixLocking, fcntl)
        for _attempt in range(_FLOCK_ATTEMPTS):
            try:
                posix_locking.flock(fd, posix_locking.LOCK_EX | posix_locking.LOCK_NB)
                return
            except BlockingIOError:
                time.sleep(_FLOCK_RETRY_DELAY_S)
        raise GofileError("BUSY", "Another process is writing this destination") from None
    else:
        import msvcrt

        # Account for the reduced msvcrt stub in Linux typeshed; verify the Windows adapter contract
        # with adapter tests and both mypy platforms.
        windows_locking = cast(_WindowsLocking, msvcrt)
        try:
            # Write a lock byte only when the file is empty, then seek to it and attempt the lock.
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, 0)
            windows_locking.locking(fd, windows_locking.LK_NBLCK, 1)
        except OSError:
            raise GofileError("BUSY", "Another process is writing this destination") from None
