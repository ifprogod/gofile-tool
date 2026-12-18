"""Adaptive segment scheduling: throughput windows, requeue-once, and overdue segments."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile
from gofile_tool.transfers.scheduler import AdaptiveScheduler


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_scheduler_shrinks_when_throughput_collapses() -> None:
    clock = FakeClock()
    sched = AdaptiveScheduler(4, clock=clock, window_s=5.0, collapse_ratio=0.7)
    clock.advance(5.0)
    sched.observe(1_000_000)  # baseline window: 200 KB/s
    assert sched.limit == 4
    clock.advance(5.0)
    sched.observe(50_000)  # 10 KB/s << 70% of baseline → collapse
    assert sched.limit == 2
    assert sched.snapshot()["reductions"] == 1


def test_scheduler_grows_back_after_recovery() -> None:
    clock = FakeClock()
    sched = AdaptiveScheduler(4, clock=clock, window_s=5.0, collapse_ratio=0.7)
    clock.advance(5.0)
    sched.observe(1_000_000)  # baseline
    clock.advance(5.0)
    sched.observe(50_000)  # collapse → 2
    assert sched.limit == 2
    clock.advance(5.0)
    sched.observe(1_000_000)  # healthy window ≥ baseline → additive grow
    assert sched.limit == 3
    assert sched.snapshot()["grows"] == 1
    clock.advance(5.0)
    sched.observe(1_000_000)
    assert sched.limit == 4  # back to the initial limit


def test_scheduler_acquire_blocks_over_the_limit() -> None:
    sched = AdaptiveScheduler(1)
    sched.acquire()
    acquired = threading.Event()

    def contender() -> None:
        sched.acquire()
        acquired.set()

    thread = threading.Thread(target=contender, daemon=True)
    thread.start()
    assert not acquired.wait(timeout=0.15)  # still blocked at the limit
    sched.release()
    assert acquired.wait(timeout=1.0)
    sched.release()
    assert sched.snapshot()["limit"] == 1


def test_scheduler_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError, match="positive integer"):
        AdaptiveScheduler(0)
    with pytest.raises(ValueError, match="positive integer"):
        AdaptiveScheduler(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="window or collapse ratio"):
        AdaptiveScheduler(2, window_s=0.0)
    with pytest.raises(ValueError, match="window or collapse ratio"):
        AdaptiveScheduler(2, collapse_ratio=1.5)


def test_scheduler_snapshot_reports_metrics() -> None:
    clock = FakeClock()
    sched = AdaptiveScheduler(3, clock=clock, window_s=5.0)
    sched.acquire()
    snap = sched.snapshot()
    assert snap["limit"] == 3
    assert snap["initial"] == 3
    assert snap["in_flight"] == 1
    assert snap["reductions"] == 0
    assert snap["grows"] == 0
    sched.release()
    assert sched.snapshot()["in_flight"] == 0
    sched.release()  # releasing an idle slot must be a no-op, not an underflow
    assert sched.snapshot()["in_flight"] == 0


def test_scheduler_keeps_floor_and_stops_at_initial_limit() -> None:
    clock = FakeClock()
    sched = AdaptiveScheduler(1, clock=clock, window_s=5.0, collapse_ratio=0.7)
    clock.advance(5.0)
    sched.observe(1_000_000)  # baseline window: 200 KB/s
    clock.advance(5.0)
    sched.observe(10_000)  # collapse at the floor: limit stays 1, baseline follows
    assert sched.limit == 1
    assert sched.snapshot()["reductions"] == 0
    clock.advance(5.0)
    sched.observe(1_000_000)  # healthy window at the initial limit: no overgrow
    clock.advance(5.0)
    sched.observe(1_000_000)
    assert sched.limit == 1
    assert sched.snapshot()["grows"] == 0


def _serve(payload: bytes, handler_extra: Any = None) -> Any:
    """Build a loopback range server; `handler_extra(range_index, counts)` may mutate replies."""

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        counts: dict[tuple[int, int], int] = {}

        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            rng = self.headers.get("Range", "")
            m = re.fullmatch(r"bytes=(\d+)-(\d+)", rng)
            if not m:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            start, end = int(m.group(1)), int(m.group(2))
            key = (start, end)
            with hit_lock:
                RangeHandler.counts[key] = RangeHandler.counts.get(key, 0) + 1
                nth = RangeHandler.counts[key]
            if handler_extra is not None:
                verdict = handler_extra(key, nth)
                if verdict == "deny":
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if verdict == "slow":
                    time.sleep(0.35)
            end = min(end, len(payload) - 1)
            chunk = payload[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)

    class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True

    hit_lock = threading.Lock()
    return ThreadedTCPServer, RangeHandler


def _run_segmented(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    handler_extra: Any = None,
    **download_kwargs: Any,
) -> list[dict[str, Any]]:
    md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    ThreadedTCPServer, RangeHandler = _serve(payload, handler_extra)
    with ThreadedTCPServer(("127.0.0.1", 0), RangeHandler) as srv:
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}/big.bin"
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.http.trusted_download_url",
                lambda u: u,
            )
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.transfer.trusted_download_url",
                lambda u: u,
            )
            client = Gofile(token="guest-tok", auth_mode="api")
            client.walk = lambda code, **kw: [  # type: ignore[method-assign]
                {"id": "file-1", "name": "big.bin", "size": len(payload), "md5": md5, "link": url}
            ]
            out = tmp_path / "seg_out"
            return client.download("code1", out, workers=2, segments=3, **download_kwargs)
        finally:
            srv.shutdown()


def test_adaptive_schedule_download_completes_and_builds_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)
    built: list[int] = []
    real = AdaptiveScheduler

    class Recorder(real):  # type: ignore[misc, valid-type]
        def __init__(self, limit: int, **kwargs: Any) -> None:
            super().__init__(limit, **kwargs)
            built.append(limit)

    monkeypatch.setattr(
        "gofile_tool.transfers.download_worker.segmented.AdaptiveScheduler", Recorder
    )
    results = _run_segmented(
        tmp_path, monkeypatch, payload, adaptive_schedule=True, resume_segments=True
    )
    assert len(results) == 1 and results[0]["ok"] is True
    assert built == [2]  # one scheduler for the two non-probe segments
    out = tmp_path / "seg_out" / "big.bin"
    assert out.read_bytes() == payload


def test_failed_segment_is_requeued_once_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)
    denied: list[tuple[int, int]] = []

    def flaky(key: tuple[int, int], nth: int) -> str | None:
        # Deny the SECOND range exactly once; the requeued attempt must succeed.
        if key[0] > 0 and not denied:
            denied.append(key)
            return "deny"
        return None

    results = _run_segmented(
        tmp_path, monkeypatch, payload, flaky, adaptive_schedule=True, resume_segments=True
    )
    assert len(results) == 1 and results[0]["ok"] is True
    assert len(denied) == 1
    out = tmp_path / "seg_out" / "big.bin"
    assert out.read_bytes() == payload
    # The requeue is visible to the TUI as a segment_retry event, and the finished
    # file lands in the activity journal with the session marker cleared.
    from gofile_tool import telemetry

    events = telemetry.read_activity(window_s=3600.0)["events"]
    journal = telemetry.state_dir() / telemetry.JOURNAL_NAME
    lines = [json.loads(x) for x in journal.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert events >= 1
    assert any(e.get("op") == "segment_retry" for e in lines)
    assert any(e.get("op") == "download" and e.get("bytes") == len(payload) for e in lines)
    assert telemetry.read_active() is None


def test_second_failure_of_a_segment_fails_the_transfer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)

    def always_deny(key: tuple[int, int], nth: int) -> str | None:
        return "deny" if key[0] > 0 else None

    results = _run_segmented(tmp_path, monkeypatch, payload, always_deny, adaptive_schedule=True)
    assert len(results) == 1 and results[0]["ok"] is False
    assert results[0]["error"]["code"] == "ACCESS_DENIED"


def test_overdue_segment_is_requeued_with_a_fresh_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(6 * 1024 * 1024 + 321)
    monkeypatch.setattr("gofile_tool.transfers.download_worker.segmented.SEGMENT_DEADLINE_S", 0.05)
    slowed: list[tuple[int, int]] = []

    def stall_once(key: tuple[int, int], nth: int) -> str | None:
        # The first attempt of the second range blows its 50 ms deadline; the
        # requeued attempt (fresh deadline, no stall) completes normally.
        if key[0] > 0 and not slowed:
            slowed.append(key)
            return "slow"
        return None

    results = _run_segmented(tmp_path, monkeypatch, payload, stall_once, adaptive_schedule=True)
    assert len(results) == 1 and results[0]["ok"] is True
    assert len(slowed) == 1
    out = tmp_path / "seg_out" / "big.bin"
    assert out.read_bytes() == payload


def test_scheduler_grows_back_when_rate_stabilizes_below_old_baseline() -> None:
    """A stable recovery under the pre-collapse baseline must still grow the limit.

    Comparing against `baseline` strands the limit: after a collapse the
    baseline only asymptotically approaches the new rate from above, so
    `rate >= baseline` never becomes true and the limit never returns.
    """
    clock = FakeClock()
    sched = AdaptiveScheduler(8, clock=clock, window_s=1.0, collapse_ratio=0.5)
    clock.advance(1.0)
    sched.observe(200 * 1024)  # baseline window: 200 KB/s
    clock.advance(1.0)
    sched.observe(10 * 1024)  # collapse → limit 4
    assert sched.limit == 4
    # Stable 120 KB/s: healthy (never within 50% of baseline) but below the
    # ~143 KB/s baseline the collapse left behind.
    for _ in range(8):
        clock.advance(1.0)
        sched.observe(120 * 1024)
    assert sched.limit == 8
    assert sched.snapshot()["grows"] >= 4


def test_scheduler_does_not_grow_while_rate_keeps_falling() -> None:
    """A slow decline (no collapse yet) must not additively grow the limit."""
    clock = FakeClock()
    sched = AdaptiveScheduler(4, clock=clock, window_s=1.0, collapse_ratio=0.5)
    clock.advance(1.0)
    sched.observe(200 * 1024)
    clock.advance(1.0)
    sched.observe(180 * 1024)
    grows_before = sched.snapshot()["grows"]
    for rate in (160, 150, 140, 130):
        clock.advance(1.0)
        sched.observe(rate * 1024)
    assert sched.snapshot()["grows"] == grows_before
