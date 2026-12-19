"""RequestLimiter paces API calls at a steady cooperative ceiling."""

from __future__ import annotations

import threading

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers.limiter import RequestLimiter


def test_request_limiter_reserves_steady_slots_without_jitter() -> None:
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    limiter = RequestLimiter(10, clock=lambda: clock[0], sleep=sleep)
    # First request goes out immediately; each later one waits exactly one interval.
    limiter.acquire()
    assert clock[0] == pytest.approx(0.0)
    limiter.acquire()
    assert clock[0] == pytest.approx(0.1)
    limiter.acquire()
    assert clock[0] == pytest.approx(0.2)
    # A caller that fell behind (clock jumped past the slot) never waits.
    clock[0] = 100.0
    limiter.acquire()
    assert clock[0] == pytest.approx(100.0)


def test_request_limiter_honours_cancel_and_deadline() -> None:
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    limiter = RequestLimiter(2, clock=lambda: clock[0], sleep=sleep)
    limiter.acquire()  # reserve slot at t=0
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GofileError) as cancelled:
        limiter.acquire(cancel=cancel)
    assert cancelled.value.code == "CANCELLED"

    limiter2 = RequestLimiter(2, clock=lambda: clock[0], sleep=sleep)
    limiter2.acquire()
    with pytest.raises(GofileError) as expired:
        limiter2.acquire(end=clock[0])  # deadline already reached before the slot
    assert expired.value.code == "DEADLINE"


def test_request_limiter_rejects_non_positive_or_non_finite_rates() -> None:
    for bad in (0, -1, float("inf"), float("nan"), True, "fast", None):
        with pytest.raises(GofileError) as invalid:
            RequestLimiter(bad)  # type: ignore[arg-type]
        assert invalid.value.code == "INVALID_INPUT"


def test_request_limiter_clamps_each_wait_to_the_deadline() -> None:
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    limiter = RequestLimiter(1, clock=lambda: clock[0], sleep=sleep)
    limiter.acquire()  # reserve the slot at t=0; next slot opens at t=1.0
    with pytest.raises(GofileError) as expired:
        limiter.acquire(end=0.5)  # deadline lands inside the pacing wait
    assert expired.value.code == "DEADLINE"
    assert clock[0] == pytest.approx(0.5)  # slept up to the deadline, not beyond


def test_request_limiter_rejects_magnitudes_isfinite_cannot_convert() -> None:
    with pytest.raises(GofileError) as invalid:
        RequestLimiter(10**400)  # math.isfinite raises OverflowError on this int
    assert invalid.value.code == "INVALID_INPUT"
