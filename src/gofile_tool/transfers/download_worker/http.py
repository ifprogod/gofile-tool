"""HTTP helpers shared by single-stream and segmented downloads."""

import os
import re
from typing import Any, Callable, Optional, Protocol

from gofile_tool import telemetry
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.i18n import translate
from gofile_tool.transfers.limiter import BandwidthLimiter, _CancelSignal


class _DownloadClient(Protocol):
    """Client members used by the worker; HTTP response data remains dynamic."""

    deadline: float
    token: Optional[str]
    retries: int
    limiter: BandwidthLimiter
    cancel_event: Optional[_CancelSignal]

    def session(self) -> Any:
        """Return the session used for download requests."""
        ...

    def remaining(self, end: float) -> float:
        """Return the seconds left before the deadline `end`."""
        ...

    def pause(self, attempt: int, end: float, retry_after: Optional[str] = None) -> None:
        """Wait before the next attempt, honoring `Retry-After` and the deadline."""
        ...


def _metadata(f: dict[str, Any], verify: bool, warnings: list[str]) -> tuple[int, Any]:
    size = f.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise GofileError("SCHEMA_ERROR", "Missing or invalid file size")
    md5 = f.get("md5")
    if (
        verify
        and md5 is not None
        and (not isinstance(md5, str) or (md5 and not re.fullmatch("[0-9a-fA-F]{32}", md5)))
    ):
        raise GofileError(
            "SCHEMA_ERROR",
            "Server supplied malformed MD5; use --no-verify only if you accept size-only verification",
        )
    if verify and not md5:
        warnings.append(translate("Server supplied no MD5; only size verified"))
    return size, md5


def _follow_redirects(
    self: _DownloadClient, s: Any, url: str, headers: dict[str, str], end: float
) -> Any:
    current = url
    for _redirects in range(6):
        r = s.get(
            current,
            headers=headers,
            stream=True,
            timeout=self.remaining(end),
            allow_redirects=False,
        )
        if r.status_code in (301, 302, 303, 307, 308):
            from urllib.parse import urljoin

            next_url = urljoin(current, r.headers.get("Location", ""))
            r.close()
            current = trusted_download_url(next_url)
            continue
        break
    else:
        raise GofileError("SCHEMA_ERROR", "Too many download redirects")
    return r


def _response_range(r: Any, offset: int, size: int) -> tuple[int, int]:
    range_end = size
    if r.status_code == 206:
        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
        if (
            not match
            or int(match[1]) != offset
            or int(match[3]) != size
            or not offset <= int(match[2]) < size
        ):
            raise GofileError("INTEGRITY_ERROR", "Invalid Content-Range")
        range_end = int(match[2]) + 1
    else:
        offset = 0  # server ignored Range: restart, never append
    if r.headers.get("Content-Encoding", "identity").lower() not in (
        "identity",
        "",
    ):
        raise GofileError("INTEGRITY_ERROR", "Unexpected compressed transfer")
    return offset, range_end


def _write_chunks(
    self: _DownloadClient,
    store: SafeStore,
    r: Any,
    offset: int,
    size: int,
    range_end: int,
    end: float,
) -> None:
    # Logical progress is tagged per destination so a restart-from-zero can
    # discard exactly this file's earlier attempt bytes (PR #100).
    segment = ("whole", str(store.path))
    with store.open(".part", "ab" if offset else "wb") as fh:
        if not offset:
            # Truncating the partial discards bytes a previous attempt already
            # counted; without this rollback logical progress overshoots the
            # file size while retries re-download the same range.
            telemetry.rollback_segment(segment)
        done = offset
        for chunk in r.iter_content(self.limiter.read_size()):
            self.remaining(end)
            if chunk:
                done += len(chunk)
                if done > size:
                    raise GofileError("INTEGRITY_ERROR", "Response exceeds advertised size")
                if done > range_end:
                    raise GofileError("INTEGRITY_ERROR", "Response exceeds advertised range")
                self.limiter.consume(len(chunk), end, self.cancel_event)
                telemetry.note_chunk(len(chunk), segment=segment)
                fh.write(chunk)
        fh.flush()
        os.fsync(fh.fileno())


def _assert_access(f: dict[str, Any]) -> None:
    if f.get("isFrozen"):
        raise GofileError(
            "CONTENT_FROZEN",
            "Content is in cold storage; GFT will not bypass service access requirements",
        )
    if f.get("canAccess") is False:
        raise GofileError("ACCESS_DENIED", "File access denied")


def _download_status_complete(
    r: Any, store: SafeStore, tmp: str, valid: Callable[[str], bool]
) -> bool:
    if r.status_code == 416:
        if valid(tmp):
            return True
        if store.size(tmp) is not None:
            store.remove(tmp)
        raise GofileError(
            "INTEGRITY_ERROR",
            "Invalid range; local partial reset",
            retryable=True,
        )
    if r.status_code == 429 or r.status_code >= 500:
        raise GofileError(
            "RATE_LIMIT" if r.status_code == 429 else "NETWORK_ERROR",
            "Download service temporarily unavailable",
            retryable=True,
            http_status=r.status_code,
        )
    if r.status_code not in (200, 206):
        raise GofileError("ACCESS_DENIED", "Download denied", http_status=r.status_code)
    return False
