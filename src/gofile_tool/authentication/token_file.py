"""Read a bounded, private CLI credential file; never echo its contents."""

import os
import stat

from gofile_tool.errors import GofileError


def read_token_file(path: str) -> str:
    """Read one token from a private regular file and reject unsafe files or contents."""
    if os.path.islink(path):
        raise GofileError("UNSAFE_PATH", "Token file must not be a symlink")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise GofileError("UNSAFE_PATH", "Token file must be a regular file")
        if os.name == "posix" and info.st_mode & 0o077:
            raise GofileError("UNSAFE_PATH", "Token file must not be accessible to group or others")
        with os.fdopen(fd, "rb", closefd=False) as source:
            raw = source.read(8193)
    finally:
        os.close(fd)
    if len(raw) > 8192:
        raise GofileError("INVALID_INPUT", "Token file is too large")
    try:
        token = raw.decode("ascii").rstrip("\r\n")
    except UnicodeDecodeError:
        raise GofileError("INVALID_INPUT", "Invalid token file content") from None
    if not token or len(token) > 8192 or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
        raise GofileError("INVALID_INPUT", "Invalid token file content")
    return token
