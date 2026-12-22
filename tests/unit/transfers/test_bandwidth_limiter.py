"""Bandwidth limiter counts bytes only after the pacing wait completes."""

from __future__ import annotations

import threading

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers.limiter import BandwidthLimiter


def test_limiter_counts_bytes_only_after_the_pacing_wait_completes() -> None:
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    progress: list[tuple[int, int]] = []
    limiter = BandwidthLimiter(
        1024,
        clock=lambda: clock[0],
        sleep=sleep,
        progress_callback=lambda amount, total: progress.append((amount, total)),
    )
    limiter.consume(1024, 1000)
    assert clock[0] == pytest.approx(1.0)
    assert progress == [(1024, 1024)] and limiter.transferred_bytes == 1024

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GofileError) as cancelled:
        limiter.consume(512, 1000, cancel)
    assert cancelled.value.code == "CANCELLED"
    with pytest.raises(GofileError) as expired:
        limiter.consume(512, clock[0])
    assert expired.value.code == "DEADLINE"
    # Neither failed wait left progress claiming bytes the caller will discard.
    assert progress == [(1024, 1024)] and limiter.transferred_bytes == 1024

    unlimited: list[tuple[int, int]] = []
    limiter_zero = BandwidthLimiter(
        0, progress_callback=lambda amount, total: unlimited.append((amount, total))
    )
    limiter_zero.consume(10, 0)
    assert unlimited == [(10, 10)] and limiter_zero.transferred_bytes == 10


def test_read_size_shrinks_only_under_a_ceiling() -> None:
    """Unpaced streams keep 1 MiB reads; paced streams read one slot at a time."""
    assert BandwidthLimiter(0).read_size() == 1 << 20
    assert BandwidthLimiter(0).read_size(default=4096) == 4096
    assert BandwidthLimiter(1_000_000).read_size() == 64 << 10
    # The paced granularity is fixed: one small read per pacing slot.
    assert BandwidthLimiter(1_000_000).read_size(default=4096) == 64 << 10
