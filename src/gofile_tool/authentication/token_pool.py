"""Thread-safe multi-account token pool for quota aggregation and rate-limit rotation."""

import os
import stat
import threading
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Optional, Union

from gofile_tool.errors import GofileError

MAX_POOL_BYTES = 1024 * 1024
MAX_POOL_TOKENS = 10_000


def _validate_single_token(token: str) -> str:
    if not token or len(token) > 8192 or any(ord(ch) < 33 or ord(ch) > 126 for ch in token):
        raise GofileError("INVALID_INPUT", "Invalid token entry in token pool")
    return token


def read_token_pool_file(path: Union[str, os.PathLike[str]]) -> list[str]:
    """Read one or more private account tokens from a 0600 UTF-8 file."""
    p = Path(path)
    if p.is_symlink():
        raise GofileError("UNSAFE_PATH", "Token pool file must not be a symlink")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(p, flags)
    except OSError as exc:
        raise GofileError("INVALID_INPUT", f"Cannot open token pool file: {exc.strerror}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise GofileError("UNSAFE_PATH", "Token pool path must be a regular file")
        if os.name == "posix" and (st.st_mode & 0o077):
            raise GofileError(
                "UNSAFE_PATH", "Token pool file permissions are too open; chmod 0600 required"
            )
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_POOL_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > MAX_POOL_BYTES:
        raise GofileError("INVALID_INPUT", "Token pool file exceeds 1 MiB")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise GofileError("INVALID_INPUT", "Token pool file must be valid UTF-8") from None
    tokens: list[str] = []
    seen: set[str] = set()
    for line in lines:
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        validated = _validate_single_token(item)
        if validated not in seen:
            seen.add(validated)
            tokens.append(validated)
        if len(tokens) > MAX_POOL_TOKENS:
            raise GofileError("INVALID_INPUT", f"Token pool exceeds {MAX_POOL_TOKENS} tokens")
    if not tokens:
        raise GofileError("INVALID_INPUT", "Token pool file contains no tokens")
    return tokens


class TokenPool:
    """Round-robin thread-safe pool of Gofile account tokens."""

    def __init__(self, tokens: Iterable[str]) -> None:
        cleaned = [
            _validate_single_token(t.strip()) for t in tokens if isinstance(t, str) and t.strip()
        ]
        deduped = list(dict.fromkeys(cleaned))
        if not deduped:
            raise GofileError("INVALID_INPUT", "TokenPool requires at least one valid token")
        self._tokens: tuple[str, ...] = tuple(deduped)
        self._index = 0
        self._lock = threading.Lock()

    @property
    def tokens(self) -> Sequence[str]:
        """Return the validated tokens in pool order."""
        return self._tokens

    def __len__(self) -> int:
        return len(self._tokens)

    def __iter__(self) -> Iterator[str]:
        return iter(self._tokens)

    def current(self) -> str:
        """Return the token the pool currently uses."""
        with self._lock:
            return self._tokens[self._index]

    def rotate(self, failed_token: Optional[str] = None) -> str:
        """Advance to the next token if `failed_token` is still active (or unconditionally)."""
        with self._lock:
            if len(self._tokens) == 1:
                return self._tokens[0]
            if failed_token is None or self._tokens[self._index] == failed_token:
                self._index = (self._index + 1) % len(self._tokens)
            return self._tokens[self._index]
