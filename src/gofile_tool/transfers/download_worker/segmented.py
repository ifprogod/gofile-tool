"""Parallel HTTP range downloads with per-segment SHA-256 checkpoints."""

import hashlib
import json
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import requests

from gofile_tool import telemetry
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.scheduler import AdaptiveScheduler

from .common import SEGMENT_BITMAP_SUFFIX
from .http import _DownloadClient, _follow_redirects, _response_range

MIN_SEGMENT_SIZE = 1 * 1024 * 1024
# An adaptive-schedule segment that has not finished in this many seconds is overdue:
# it is cancelled, requeued at the back of the line, and given a fresh deadline.
SEGMENT_DEADLINE_S = 180.0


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
    adaptive_schedule: bool = False,
) -> bool:
    """Download non-overlapping HTTP byte ranges in parallel using `os.pwrite`.

    With `resume_bitmap=True`, per-segment SHA-256 checkpoints are kept in `.part.gftseg`, so an
    interrupted download resumes only the missing segments on the next run.

    With `adaptive_schedule=True`, segment fetches run through an `AdaptiveScheduler` that shrinks
    concurrency when throughput collapses, and a failed or overdue segment is requeued at the back
    of the line once before it fails the transfer.
    """
    pwrite = getattr(os, "pwrite", None)
    if pwrite is None or segments <= 1 or size < MIN_SEGMENT_SIZE * 2:
        return False
    # Telemetry keys must be file-scoped: parallel downloads reuse segment
    # indexes, and a bare `seg_idx` would let one file's rollback subtract
    # another file's bytes from logical progress.
    seg_scope = str(store.path)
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
            seg_idx: int,
            seg_start: int,
            seg_end: int,
            allow_200_fallback: bool = False,
            deadline: Optional[float] = None,
            deadline_from_grant: bool = False,
        ) -> str:
            """Download one segment into its offset and return how it was satisfied."""
            if str(seg_idx) in completed:
                return "cached_206"
            if deadline_from_grant:
                # The caller (adaptive worker) grants both the scheduler and the
                # AIMD controller slots before this runs: start the segment
                # budget at function entry so queueing behind a shrunken
                # window cannot burn it.
                deadline = time.monotonic() + SEGMENT_DEADLINE_S
            hard_end = min(end, deadline) if deadline is not None else end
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
                        r = _follow_redirects(self, s, url, headers, hard_end)
                        with r:
                            retry_after = r.headers.get("Retry-After")
                            if allow_200_fallback and r.status_code == 200:
                                pos = 0
                                for chunk in r.iter_content(self.limiter.read_size()):
                                    self.remaining(hard_end)
                                    if chunk:
                                        if pos + len(chunk) > size:
                                            raise GofileError(
                                                "INTEGRITY_ERROR",
                                                "Response exceeds advertised size",
                                            )
                                        self.limiter.consume(
                                            len(chunk), hard_end, self.cancel_event
                                        )
                                        telemetry.note_chunk(
                                            len(chunk), segment=(seg_scope, seg_idx)
                                        )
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
                            for chunk in r.iter_content(self.limiter.read_size()):
                                self.remaining(hard_end)
                                if chunk:
                                    if written + len(chunk) > expected_len:
                                        raise GofileError(
                                            "INTEGRITY_ERROR", "Segment exceeds expected range"
                                        )
                                    self.limiter.consume(len(chunk), hard_end, self.cancel_event)
                                    telemetry.note_chunk(len(chunk), segment=(seg_scope, seg_idx))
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
                # This attempt's streamed bytes will be re-downloaded (retry or
                # raise): roll them back out of logical progress before either.
                telemetry.rollback_segment((seg_scope, seg_idx))
                if not err.retryable or attempt == self.retries:
                    raise err
                self.pause(attempt, hard_end, retry_after)
                attempt += 1

        seg_deadline = time.monotonic() + SEGMENT_DEADLINE_S if adaptive_schedule else None
        first_mode = fetch_range(
            0,
            ranges[0][0],
            ranges[0][1],
            allow_200_fallback=not completed,
            deadline=seg_deadline,
        )
        telemetry.finish_segment((seg_scope, 0))
        if first_mode == "full_200":
            store.remove(SEGMENT_BITMAP_SUFFIX)
            os.fsync(rw_fd)
            return True

        errors: list[BaseException] = []

        def worker(indexed_bounds: tuple[int, tuple[int, int]]) -> None:
            """Run one gated segment fetch and keep the first failure."""
            if errors:
                return
            s_idx, bounds = indexed_bounds
            try:
                gated(
                    controller, fetch_range, s_idx, bounds[0], bounds[1], allow_200_fallback=False
                )
                telemetry.finish_segment((seg_scope, s_idx))
            except BaseException as exc:
                with err_lock:
                    if not errors:
                        errors.append(exc)

        indexed_rest = [(i, ranges[i]) for i in range(1, len(ranges))]
        controller = transfer_window(self, min(len(indexed_rest), segments))
        max_workers = min(len(indexed_rest), segments)
        if not adaptive_schedule:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                list(pool.map(worker, indexed_rest))
            if errors:
                raise errors[0]
        else:
            # Scheduling layer: workers pull from a shared queue so a failed or overdue
            # segment can be requeued at the back with a fresh deadline instead of
            # failing the whole transfer on its first bad luck.
            pending: deque[tuple[int, tuple[int, int]]] = deque(indexed_rest)
            attempts: dict[int, int] = {}
            queue_lock = threading.Lock()
            scheduler = AdaptiveScheduler(max_workers)

            def adaptive_worker() -> None:
                while True:
                    with queue_lock:
                        if errors or not pending:
                            return
                        item = pending.popleft()
                    s_idx, bounds = item
                    scheduler.acquire()
                    try:
                        # `deadline_from_grant` starts the budget inside
                        # `fetch_range`, i.e. after BOTH the scheduler slot and
                        # the AIMD controller slot have been granted — a worker
                        # queued behind a shrunken window must not burn its
                        # attempt budget while waiting.
                        gated(
                            controller,
                            fetch_range,
                            s_idx,
                            bounds[0],
                            bounds[1],
                            allow_200_fallback=False,
                            deadline_from_grant=True,
                        )
                        telemetry.finish_segment((seg_scope, s_idx))
                        scheduler.observe(bounds[1] - bounds[0] + 1)
                    except BaseException as exc:
                        with queue_lock:
                            used = attempts.get(s_idx, 0)
                            if used < 1 and not errors:
                                attempts[s_idx] = used + 1
                                pending.append(item)
                                telemetry.append_event("segment_retry", segment=s_idx)
                            elif not errors:
                                errors.append(exc)
                    finally:
                        scheduler.release()

            threads = [threading.Thread(target=adaptive_worker) for _ in range(max_workers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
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
