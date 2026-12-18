"""Refresh a read URL without changing credentials or accepting a new file identity."""

import re
from collections.abc import Mapping
from typing import Any, Optional, Protocol

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import trusted_download_url


class _RefreshClient(Protocol):
    def info(self, code: str, *, password: Optional[str], _end: float) -> Mapping[str, Any]:
        """Return the current metadata of one content id."""
        ...


def refresh_link(
    client: _RefreshClient,
    original: Mapping[str, Any],
    end: float,
    password: Optional[str] = None,
) -> str:
    """Return a fresh download URL for the same file identity, or raise."""
    file_id, size, md5 = original.get("id"), original.get("size"), original.get("md5")
    if (
        not isinstance(file_id, str)
        or not file_id.strip()
        or not isinstance(size, int)
        or isinstance(size, bool)
        or size < 0
        or not isinstance(md5, str)
        or not re.fullmatch(r"[0-9a-fA-F]{32}", md5)
    ):
        raise GofileError("INTEGRITY_ERROR", "Refreshed link does not identify the original file")
    fresh = client.info(file_id, password=password, _end=end)["data"]
    if fresh.get("canAccess") is False or fresh.get("isFrozen"):
        raise GofileError("ACCESS_DENIED", "Refreshed content is not accessible")
    fresh_size, fresh_md5 = fresh.get("size"), fresh.get("md5")
    if (
        fresh.get("id") != file_id
        or fresh.get("type") != "file"
        or not isinstance(fresh_size, int)
        or isinstance(fresh_size, bool)
        or fresh_size != size
        or not isinstance(fresh_md5, str)
        or fresh_md5.lower() != md5.lower()
    ):
        raise GofileError("INTEGRITY_ERROR", "Refreshed link does not identify the original file")
    return trusted_download_url(fresh.get("link"))
