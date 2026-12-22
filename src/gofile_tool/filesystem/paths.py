"""Portable name validation and URL policy."""

import os
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import urlsplit

from gofile_tool.errors import GofileError


def normalize_code(value: object) -> str:
    """Return the content code from a code or Gofile URL; reject anything else."""
    if not isinstance(value, str) or not value.strip():
        raise GofileError("INVALID_INPUT", "A content code or Gofile URL is required")
    value = value.strip()
    if "://" in value:
        try:
            u = urlsplit(value)
            port = u.port
        except ValueError:
            raise GofileError("INVALID_INPUT", "Malformed Gofile URL") from None
        if (
            u.scheme != "https"
            or u.hostname not in ("gofile.io", "www.gofile.io")
            or u.username
            or u.password
            or port not in (None, 443)
        ):
            raise GofileError("INVALID_INPUT", "Expected an HTTPS gofile.io/d/<code> URL")
        match = re.fullmatch(r"/d/([A-Za-z0-9-]+)/?", u.path)
        if not match:
            raise GofileError("INVALID_INPUT", "Invalid Gofile URL path; expected /d/<code>")
        value = match[1]
    if not re.fullmatch(r"[A-Za-z0-9-]{1,128}", value):
        raise GofileError("INVALID_INPUT", "Invalid content code")
    return value


def component(name: object) -> str:
    """Return one safe path component, or raise `UNSAFE_PATH`."""
    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or any(c in name for c in '/\\:<>"|?*')
        or any(ord(c) < 32 for c in name)
        or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in name)
        or len(name.encode("utf-8")) > 255
        or name.startswith(".gft-")
        or name.endswith((" ", "."))
        # Win32 also reserves ISO-8859-1 superscript digits in COM/LPT names.
        or re.fullmatch(
            r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])(\..*)?", name, re.I
        )
    ):
        raise GofileError("UNSAFE_PATH", "Unsafe filename or folder component")
    return name


def is_safe_component(name: object) -> bool:
    """Return True when `name` is a safe single path component."""
    try:
        component(name)
    except GofileError:
        return False
    return True


def printable_name(name: object, limit: int = 80) -> str:
    """Render an untrusted remote name for a warning without control characters."""
    text = name if isinstance(name, str) else str(name)
    return "".join(ch if ch.isprintable() else "?" for ch in text)[:limit]


class NameGuard:
    """Policy for remote names: skip unsafe entries with a warning, or fail when strict.

    Unsafe children are skipped and reported through the client's warning sink so that one hostile
    name does not abort a whole-folder listing; `strict` restores fail-fast behaviour.
    """

    WARNING_LIMIT = 20

    def __init__(self, client: Any = None) -> None:
        self.strict = bool(getattr(client, "strict_names", False))
        sink = getattr(client, "warnings", None)
        self._sink: Optional[list[str]] = sink if isinstance(sink, list) else None
        self.local: list[str] = []
        self.skipped = 0

    def _emit(self, message: str) -> None:
        if self._sink is not None:
            self._sink.append(message)
        else:
            self.local.append(message)

    def allows(self, name: object) -> bool:
        """Accept a safe name; otherwise skip it, or raise in strict mode."""
        if is_safe_component(name):
            return True
        if self.strict:
            component(name)
        self.skipped += 1
        if self.skipped <= self.WARNING_LIMIT:
            self._emit(f"Skipped remote entry with unsafe name: {printable_name(name)!r}")
        elif self.skipped == self.WARNING_LIMIT + 1:
            self._emit("Further unsafe remote names are omitted from this warning list")
        return False


def safe_destination(root: Union[str, os.PathLike[str]], f: Mapping[str, Any]) -> Path:
    """Return the local path for remote record `f` under `root`, rejecting escapes."""
    raw = f.get("_parts", [])
    if not isinstance(raw, (list, tuple)):
        raise GofileError("UNSAFE_PATH", "Invalid folder components")
    if f.get("_path"):
        # Legacy metadata compatibility, only slash-delimited relative components.
        raw = str(f["_path"]).split("/")
    parts = [component(x) for x in raw] + [component(f.get("name"))]
    root = Path(root).resolve()
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise GofileError("UNSAFE_PATH", "Symlink output paths are not allowed")
    try:
        current.resolve().relative_to(root)
    except ValueError:
        raise GofileError("UNSAFE_PATH", "Output escapes download directory") from None
    for suffix in (".part", ".part.json"):
        if Path(str(current) + suffix).is_symlink():
            raise GofileError("UNSAFE_PATH", "Symlink partial files are not allowed")
    return current


def trusted_download_url(url: object) -> str:
    """Return `url` only when it is an HTTPS Gofile download host without credentials."""
    if not isinstance(url, str):
        raise GofileError("SCHEMA_ERROR", "Missing download URL")
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise GofileError("SCHEMA_ERROR", "Malformed download URL") from None
    if (
        u.scheme != "https"
        or not u.hostname
        or not u.hostname.endswith(".gofile.io")
        or u.username
        or u.password
        or port not in (None, 443)
    ):
        raise GofileError("SCHEMA_ERROR", "Download URL must be an HTTPS Gofile subdomain")
    return url
