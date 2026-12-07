"""One-file transfer: retries, ranges, segmented bitmap checkpoints, and atomic publication."""

import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional, Protocol, Union, cast

import requests

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import safe_destination
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.i18n import translate
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.limiter import BandwidthLimiter, _CancelSignal

MAX_SEGMENTS = 128
MIN_SEGMENT_SIZE = 1 * 1024 * 1024
SEGMENT_BITMAP_SUFFIX = ".part.gftseg"


class _DownloadClient(Protocol):
    """Client members used by the worker; HTTP response data remains dynamic."""

    deadline: float
    token: Optional[str]
    retries: int
    limiter: BandwidthLimiter
    cancel_event: Optional[_CancelSignal]

    def session(self) -> Any: ...

    def remaining(self, end: float) -> float: ...

    def pause(self, attempt: int, end: float, retry_after: Optional[str] = None) -> None: ...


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
    with store.open(".part", "ab" if offset else "wb") as fh:
        done = offset
        for chunk in r.iter_content(1 << 20):
            self.remaining(end)
            if chunk:
                done += len(chunk)
                if done > size:
                    raise GofileError("INTEGRITY_ERROR", "Response exceeds advertised size")
                if done > range_end:
                    raise GofileError("INTEGRITY_ERROR", "Response exceeds advertised range")
                self.limiter.consume(len(chunk), end, self.cancel_event)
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


def _prepare_partial(
    store: SafeStore, tmp: str, identity: dict[str, Any], size: int, resumable: bool
) -> None:
    if store.size(tmp) is not None:
        try:
            previous = store.read_manifest()
        except (OSError, ValueError):
            previous = None
        if (
            not isinstance(previous, dict)
            or type(previous.get("size")) is not int
            or previous != identity
            or not resumable
        ):
            store.remove(tmp)
        else:
            partial_size = store.size(tmp)
            if partial_size is not None and partial_size > size:
                store.remove(tmp)
    store.write_manifest(identity)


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


def _load_verified_bitmap(
    store: SafeStore, rw_fd: int, size: int, ranges: list[tuple[int, int]]
) -> dict[str, str]:
    pread = getattr(os, "pread", None)
    if pread is None or store.size(".part") != size:
        return {}
    try:
        with store.open(SEGMENT_BITMAP_SUFFIX) as bfh:
            doc = json.load(bfh)
    except (FileNotFoundError, ValueError, OSError):
        return {}
    if (
        not isinstance(doc, dict)
        or doc.get("size") != size
        or doc.get("ranges") != [[lo, hi] for lo, hi in ranges]
        or not isinstance(doc.get("done"), dict)
    ):
        return {}
    verified: dict[str, str] = {}
    for k, sha_hex in doc["done"].items():
        if not isinstance(k, str) or not k.isdigit() or not isinstance(sha_hex, str):
            continue
        idx = int(k)
        if 0 <= idx < len(ranges):
            lo, hi = ranges[idx]
            data = pread(rw_fd, hi - lo + 1, lo)
            if len(data) == hi - lo + 1 and hashlib.sha256(data).hexdigest() == sha_hex:
                verified[k] = sha_hex
    return verified


def _save_bitmap(
    store: SafeStore, size: int, ranges: list[tuple[int, int]], done: dict[str, str]
) -> None:
    payload = {
        "size": size,
        "ranges": [[lo, hi] for lo, hi in ranges],
        "done": dict(done),
    }
    with store.open(SEGMENT_BITMAP_SUFFIX, "wb") as bfh:
        bfh.write(json.dumps(payload).encode("utf-8"))
        bfh.flush()
        os.fsync(bfh.fileno())


def _transfer_segmented(
    self: _DownloadClient,
    store: SafeStore,
    url: str,
    size: int,
    segments: int,
    end: float,
    *,
    resume_bitmap: bool = False,
) -> bool:
    """Download non-overlapping HTTP byte ranges in parallel using `os.pwrite`.

    When `resume_bitmap=True`, persists per-segment SHA-256 checkpoints in `.part.gftseg`
    so interrupted downloads resume only missing HTTP Range segments on the next run.
    """
    pwrite = getattr(os, "pwrite", None)
    if pwrite is None or segments <= 1 or size < MIN_SEGMENT_SIZE * 2:
        return False
    count = min(segments, max(2, size // MIN_SEGMENT_SIZE))
    step = (size + count - 1) // count
    ranges = [
        (i * step, min(size - 1, (i + 1) * step - 1)) for i in range(count) if i * step < size
    ]

    rw_fd = store.open_rw_fd(".part")
    completed: dict[str, str] = {}
    err_lock = threading.Lock()
    try:
        if resume_bitmap:
            completed = _load_verified_bitmap(store, rw_fd, size, ranges)
        if not completed:
            os.ftruncate(rw_fd, size)

        def fetch_range(
            seg_idx: int, seg_start: int, seg_end: int, allow_200_fallback: bool = False
        ) -> str:
            if str(seg_idx) in completed:
                return "cached_206"
            expected_len = seg_end - seg_start + 1
            headers = {
                "Cookie": f"accountToken={self.token}",
                "Accept-Encoding": "identity",
                "Range": f"bytes={seg_start}-{seg_end}",
            }
            attempt = 0
            while True:
                retry_after = None
                try:
                    with self.session() as s:
                        r = _follow_redirects(self, s, url, headers, end)
                        with r:
                            retry_after = r.headers.get("Retry-After")
                            if allow_200_fallback and r.status_code == 200:
                                pos = 0
                                for chunk in r.iter_content(1 << 20):
                                    self.remaining(end)
                                    if chunk:
                                        if pos + len(chunk) > size:
                                            raise GofileError(
                                                "INTEGRITY_ERROR",
                                                "Response exceeds advertised size",
                                            )
                                        self.limiter.consume(len(chunk), end, self.cancel_event)
                                        pwrite(rw_fd, chunk, pos)
                                        pos += len(chunk)
                                if pos != size:
                                    raise GofileError(
                                        "INTEGRITY_ERROR",
                                        "Incomplete full-body fallback",
                                        retryable=True,
                                    )
                                return "full_200"
                            if r.status_code == 429 or r.status_code >= 500:
                                raise GofileError(
                                    "RATE_LIMIT" if r.status_code == 429 else "NETWORK_ERROR",
                                    "Download service temporarily unavailable",
                                    retryable=True,
                                    http_status=r.status_code,
                                )
                            if r.status_code != 206:
                                raise GofileError(
                                    "ACCESS_DENIED",
                                    "Segmented range denied",
                                    http_status=r.status_code,
                                )
                            actual_start, actual_end_excl = _response_range(r, seg_start, size)
                            if actual_start != seg_start or actual_end_excl != seg_end + 1:
                                raise GofileError("INTEGRITY_ERROR", "Segment range mismatch")
                            written = 0
                            seg_sha = hashlib.sha256()
                            for chunk in r.iter_content(1 << 20):
                                self.remaining(end)
                                if chunk:
                                    if written + len(chunk) > expected_len:
                                        raise GofileError(
                                            "INTEGRITY_ERROR", "Segment exceeds expected range"
                                        )
                                    self.limiter.consume(len(chunk), end, self.cancel_event)
                                    pwrite(rw_fd, chunk, seg_start + written)
                                    seg_sha.update(chunk)
                                    written += len(chunk)
                            if written != expected_len:
                                raise GofileError(
                                    "NETWORK_ERROR", "Truncated HTTP range segment", retryable=True
                                )
                            if resume_bitmap:
                                with err_lock:
                                    completed[str(seg_idx)] = seg_sha.hexdigest()
                                    _save_bitmap(store, size, ranges, completed)
                            return "ok_206"
                except requests.RequestException:
                    err = GofileError("NETWORK_ERROR", "Download connection failed", retryable=True)
                except GofileError as e:
                    err = e
                if not err.retryable or attempt == self.retries:
                    raise err
                self.pause(attempt, end, retry_after)
                attempt += 1

        first_mode = fetch_range(0, ranges[0][0], ranges[0][1], allow_200_fallback=not completed)
        if first_mode == "full_200":
            store.remove(SEGMENT_BITMAP_SUFFIX)
            os.fsync(rw_fd)
            return True

        errors: list[BaseException] = []

        def worker(indexed_bounds: tuple[int, tuple[int, int]]) -> None:
            if errors:
                return
            s_idx, bounds = indexed_bounds
            try:
                gated(
                    controller, fetch_range, s_idx, bounds[0], bounds[1], allow_200_fallback=False
                )
            except BaseException as exc:
                with err_lock:
                    if not errors:
                        errors.append(exc)

        indexed_rest = [(i, ranges[i]) for i in range(1, len(ranges))]
        controller = transfer_window(self, min(len(indexed_rest), segments))
        with ThreadPoolExecutor(max_workers=min(len(indexed_rest), segments)) as pool:
            list(pool.map(worker, indexed_rest))
        if errors:
            raise errors[0]
        store.remove(SEGMENT_BITMAP_SUFFIX)
        os.fsync(rw_fd)
        return True
    except BaseException:
        if not (resume_bitmap and completed):
            store.remove(".part")
            store.remove(SEGMENT_BITMAP_SUFFIX)
        else:
            os.fsync(rw_fd)
        raise
    finally:
        os.close(rw_fd)


def transfer_one(
    self: _DownloadClient,
    f: dict[str, Any],
    outdir: Union[str, os.PathLike[str]],
    verify: bool = True,
    *,
    segments: int = 1,
    resume_segments: bool = False,
    discard_on_cancel: bool = False,
    _end: Optional[float] = None,
    _refresh: Optional[Callable[[dict[str, Any], float], str]] = None,
) -> dict[str, Any]:
    end = _end if _end is not None else time.monotonic() + self.deadline
    warnings: list[str] = []
    store = None
    failure_result: Optional[dict[str, Any]] = None
    try:
        _assert_access(f)
        dst = safe_destination(outdir, f)
        store = SafeStore(outdir, f).__enter__()
        url = trusted_download_url(f.get("link"))
        size, md5 = _metadata(f, verify, warnings)
        tmp = ".part"
        identity = dict(id=f.get("id"), size=size, md5=md5)
        file_id = identity["id"]
        resumable = isinstance(file_id, str) and bool(file_id.strip())

        active_store = store

        def valid(path: str) -> bool:
            self.remaining(end)
            if active_store.size(path) != size:
                return False
            if verify and md5:
                h = hashlib.md5(usedforsecurity=False)
                with active_store.open(path) as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        self.remaining(end)
                        h.update(chunk)
                return h.hexdigest().lower() == cast(str, md5).lower()
            return True

        if store.size("") is not None:
            if valid(""):
                return dict(
                    file=f["name"],
                    path=str(dst),
                    size=size,
                    ok=True,
                    skipped=True,
                    warnings=warnings,
                )
            raise GofileError(
                "COLLISION",
                "Existing destination differs; move it or choose another output directory",
            )
        _prepare_partial(store, tmp, identity, size, resumable)
        has_bitmap = resume_segments and resumable and store.size(SEGMENT_BITMAP_SUFFIX) is not None
        if segments > 1 and ((store.size(tmp) or 0) == 0 or has_bitmap):
            seg_kw: dict[str, bool] = (
                {"resume_bitmap": True} if (resume_segments and resumable) else {}
            )
            if _transfer_segmented(self, store, url, size, segments, end, **seg_kw):
                if not valid(tmp):
                    store.remove(tmp)
                    store.remove(SEGMENT_BITMAP_SUFFIX)
                    raise GofileError("INTEGRITY_ERROR", "Segmented checksum verification failed")
                if store.size("") is not None:
                    raise GofileError("COLLISION", "Destination appeared during download")
                store.commit()
                return dict(
                    file=f["name"],
                    path=str(dst),
                    size=size,
                    ok=True,
                    md5_ok=True if verify and md5 else None,
                    segments=segments,
                    warnings=warnings,
                )

        def whole_file() -> None:
            nonlocal url
            attempt = 0
            refreshed = False
            while True:
                if attempt and not resumable:
                    store.remove(tmp)
                if valid(tmp):
                    return
                offset = store.size(tmp)
                if offset is None:
                    offset = 0
                if offset == size and (store.size(tmp) is not None):
                    store.remove(tmp)
                    offset = 0
                headers = {"Cookie": f"accountToken={self.token}", "Accept-Encoding": "identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                retry_after = None
                try:
                    with self.session() as s:
                        r = _follow_redirects(self, s, url, headers, end)
                        with r:
                            retry_after = r.headers.get("Retry-After")
                            if (
                                r.status_code in (401, 403)
                                and _refresh is not None
                                and not refreshed
                            ):
                                url = _refresh(f, end)
                                refreshed = True
                                continue
                            if _download_status_complete(r, store, tmp, valid):
                                return
                            offset, range_end = _response_range(r, offset, size)
                            _write_chunks(self, store, r, offset, size, range_end, end)
                    if not valid(tmp):
                        if (store.size(tmp) is not None) and store.size(tmp) == size:
                            store.remove(tmp)
                        raise GofileError(
                            "INTEGRITY_ERROR",
                            "Size or checksum verification failed",
                            retryable=True,
                        )
                    return
                except requests.RequestException:
                    error = GofileError(
                        "NETWORK_ERROR", "Download connection failed", retryable=True
                    )
                except GofileError as e:
                    error = e
                if not error.retryable or attempt == self.retries:
                    raise error
                self.pause(attempt, end, retry_after)
                attempt += 1

        gated(transfer_window(self, 1), whole_file)
        if not valid(tmp):
            raise GofileError("INTEGRITY_ERROR", "File validation failed")
        if store.size("") is not None:
            raise GofileError("COLLISION", "Destination appeared during download")
        store.commit()
        return dict(
            file=f["name"],
            path=str(dst),
            size=size,
            ok=True,
            md5_ok=True if verify and md5 else None,
            warnings=warnings,
        )
    except GofileError as e:
        if discard_on_cancel and e.code == "CANCELLED" and store is not None:
            # Callers that cannot resume later (e.g. a cancelled MCP call) must not
            # leave partial payloads or identity manifests behind.
            try:
                for leftover in (".part", ".part.json", SEGMENT_BITMAP_SUFFIX):
                    store.remove(leftover)
            except OSError:
                pass
        failure_result = dict(file=f.get("name"), ok=False, error=e.as_dict())
        return failure_result
    except OSError:
        failure_result = dict(
            file=f.get("name"),
            ok=False,
            error=GofileError("FILESYSTEM_ERROR", "Cannot write download output").as_dict(),
        )
        return failure_result
    finally:
        if store is not None:
            primary_exception = sys.exc_info()[0] is not None
            try:
                store.close()
            except OSError:
                if failure_result is not None:
                    failure_result.setdefault("warnings", []).append(
                        translate("Download cleanup failed; resource state may be uncertain")
                    )
                elif not primary_exception:
                    raise
