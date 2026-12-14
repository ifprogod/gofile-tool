"""No-clobber publication of finished files on every supported platform."""

from __future__ import annotations

import contextlib
import os

# An exclusive create reserves a name without following a symbolic link: it fails with `EEXIST`
# when anything, including a link, already holds the name.
_RESERVE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)


def link_noreplace(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    src_dir_fd: int | None = None,
    dst_dir_fd: int | None = None,
) -> None:
    """Give `destination` the finished file `source` without replacing an existing entry.

    A hard link makes `destination` appear complete in one step and raises `FileExistsError` when
    the name is taken. A Python built without `os.link` (Termux on Android) reserves the name with
    an exclusive create and then moves `source` into it; that keeps the no-clobber guarantee but
    can expose an empty `destination` for an instant. A hard link leaves `source` in place and the
    move consumes it, so callers remove `source` afterwards only when it still exists.
    """
    link = getattr(os, "link", None)
    if link is not None:
        link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=False,
        )
        return
    descriptor = os.open(destination, _RESERVE_FLAGS, 0o600, dir_fd=dst_dir_fd)
    try:
        os.close(descriptor)
        os.replace(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
    except BaseException:
        # The reservation is an empty file this call created; drop it so a failed publication
        # leaves no entry behind.
        with contextlib.suppress(OSError):
            os.unlink(destination, dir_fd=dst_dir_fd)
        raise
