"""Throughput-aware segment scheduling (`download --adaptive-schedule`).

A scheduling layer ABOVE the AIMD pacing window: it watches achieved segment throughput
and shrinks how many segments are scheduled concurrently when the cluster collapses,
then grows back additively once throughput recovers. It never touches the byte-offset
map or the HTTP retry budget — only the order and count of scheduled segment fetches.
"""

import threading
import time
from typing import Any, Callable

# A window below 70% of the EWMA baseline collapses concurrency; recovery grows it back.
COLLAPSE_RATIO = 0.7
WINDOW_S = 5.0
EWMA_ALPHA = 0.3


class AdaptiveScheduler:
    """Thread-safe concurrency limiter driven by rolling throughput windows."""

    def __init__(
        self,
        limit: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        window_s: float = WINDOW_S,
        collapse_ratio: float = COLLAPSE_RATIO,
    ) -> None:
        if type(limit) is not int or limit < 1:
            raise ValueError("AdaptiveScheduler limit must be a positive integer")
        if window_s <= 0 or not 0 < collapse_ratio < 1:
            raise ValueError("Invalid scheduler window or collapse ratio")
        self._initial = limit
        self._limit = limit
        self._clock = clock
        self._window_s = window_s
        self._ratio = collapse_ratio
        self._cond = threading.Condition()
        self._in_flight = 0
        self._window_start = clock()
        self._window_bytes = 0
        self._baseline: float = 0.0
        self._ewma: float = 0.0
        self._has_baseline = False
        # Throughput of the previous evaluated window; growth compares against
        # this instead of the baseline, which asymptotically chases the current
        # rate and would otherwise block the limit from ever growing back.
        self._last_rate: float = 0.0
        self._reductions = 0
        self._grows = 0

    @property
    def limit(self) -> int:
        """Return the current concurrency limit."""
        with self._cond:
            return self._limit

    def acquire(self) -> None:
        """Block until a slot is free under the CURRENT limit, then reserve one."""
        with self._cond:
            while self._in_flight >= self._limit:
                self._cond.wait(timeout=0.05)
            self._in_flight += 1

    def release(self) -> None:
        """Return a reserved slot and wake waiters."""
        with self._cond:
            if self._in_flight > 0:
                self._in_flight -= 1
            self._cond.notify_all()

    def observe(self, nbytes: int) -> None:
        """Record `nbytes` finished by one segment; evaluate the window at its edge.

        The first full window only establishes the baseline. Later windows below
        `collapse_ratio` of the baseline halve the limit (floor 1) and pull the
        baseline down with the new normal; healthy windows nudge the baseline up and
        grow the limit back toward the initial value one step at a time.
        """
        now = self._clock()
        with self._cond:
            self._window_bytes += max(0, int(nbytes))
            elapsed = now - self._window_start
            if elapsed < self._window_s:
                return
            rate = self._window_bytes / elapsed
            self._window_start = now
            self._window_bytes = 0
            if not self._has_baseline:
                self._baseline = rate
                self._ewma = rate
                self._has_baseline = True
                self._last_rate = rate
                return
            self._ewma = EWMA_ALPHA * rate + (1 - EWMA_ALPHA) * self._ewma
            previous_rate = self._last_rate
            self._last_rate = rate
            if rate < self._ratio * self._baseline:
                if self._limit > 1:
                    self._limit = max(1, self._limit // 2)
                    self._reductions += 1
                    self._cond.notify_all()
                self._baseline = self._ewma
            else:
                self._baseline = EWMA_ALPHA * rate + (1 - EWMA_ALPHA) * self._baseline
                # Grow when throughput holds or recovers versus the previous
                # window. Comparing to `self._baseline` strands the limit: the
                # baseline chases the current rate from above, so a stable
                # recovery (e.g. 120 KB/s after a collapse under a 143 KB/s
                # baseline) never satisfies `rate >= baseline`.
                if rate >= previous_rate and self._limit < self._initial:
                    self._limit += 1
                    self._grows += 1
                    self._cond.notify_all()

    def snapshot(self) -> dict[str, Any]:
        """Return diagnostic metrics for tests and telemetry."""
        with self._cond:
            return {
                "limit": self._limit,
                "initial": self._initial,
                "in_flight": self._in_flight,
                "reductions": self._reductions,
                "grows": self._grows,
                "ewma_bps": self._ewma,
                "baseline_bps": self._baseline,
            }
