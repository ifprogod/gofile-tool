"""Additive-increase multiplicative-decrease (AIMD) concurrency controller.

Active worker concurrency grows during clean transfer intervals and is halved on HTTP 429 rate
limits or transient network saturation.
"""

import threading
from typing import Any, Callable, Optional, TypeVar

from gofile_tool.errors import GofileError

# Only congestion signals shrink the window; deadline expiry or cancellation is not congestion.
THROTTLE_CODES = frozenset({"RATE_LIMIT", "NETWORK_ERROR"})

_T = TypeVar("_T")


class AIMDController:
    """Thread-safe AIMD congestion window controller (`min_window .. max_window`)."""

    def __init__(
        self,
        *,
        initial: int = 4,
        min_window: int = 1,
        max_window: int = 128,
        additive_step: int = 1,
        backoff_factor: float = 0.5,
    ) -> None:
        if min_window < 1 or max_window < min_window:
            raise ValueError("Invalid AIMD window bounds")
        if not 0.1 <= backoff_factor < 1.0 or additive_step < 1:
            raise ValueError("Invalid AIMD step or backoff factor")
        self._min = min_window
        self._max = max_window
        self._step = additive_step
        self._factor = backoff_factor
        self._window = max(min_window, min(initial, max_window))
        self._in_flight = 0
        self._success_streak = 0
        self._throttles = 0
        self._cond = threading.Condition()

    @property
    def window(self) -> int:
        """Return the current concurrency window."""
        with self._cond:
            return self._window

    @property
    def throttles(self) -> int:
        """Return how many times the window was reduced by congestion."""
        with self._cond:
            return self._throttles

    def acquire(self) -> int:
        """Block until `in_flight < window`, then reserve one slot and return active window."""
        with self._cond:
            while self._in_flight >= self._window:
                self._cond.wait(timeout=0.05)
            self._in_flight += 1
            return self._window

    def release_success(self) -> int:
        """Release a slot after a clean operation and grow the window once a full window succeeds."""
        with self._cond:
            if self._in_flight > 0:
                self._in_flight -= 1
            self._success_streak += 1
            if self._success_streak >= self._window and self._window < self._max:
                self._window = min(self._max, self._window + self._step)
                self._success_streak = 0
            self._cond.notify_all()
            return self._window

    def release_throttle(self) -> int:
        """Release a slot after a 429/timeout and multiplicatively shrink the window."""
        with self._cond:
            if self._in_flight > 0:
                self._in_flight -= 1
            self._success_streak = 0
            self._throttles += 1
            shrunk = int(self._window * self._factor)
            self._window = max(self._min, shrunk)
            self._cond.notify_all()
            return self._window

    def snapshot(self) -> dict[str, int]:
        """Return diagnostic metrics snapshot."""
        with self._cond:
            return {
                "window": self._window,
                "min_window": self._min,
                "max_window": self._max,
                "in_flight": self._in_flight,
                "throttles": self._throttles,
            }


def transfer_window(
    client: Any, concurrency: int, *, fresh: bool = False
) -> Optional[AIMDController]:
    """Return the client's transfer AIMD window, or None when adaptive pacing is off.

    `fresh=True` starts a new transfer: a client that records its windows drops the one an earlier
    transfer left behind, so this transfer starts at `concurrency` instead of inheriting a window
    that was sized for another concurrency or shrunk by that transfer's 429s. Inner units of one
    transfer call without `fresh` and share its window.

    Duck-typed clients without the method run unthrottled.
    """
    factory = getattr(client, "transfer_window", None)
    if not callable(factory):
        return None
    if fresh:
        starter = getattr(client, "start_transfer", None)
        if callable(starter):
            starter()
    window = factory(concurrency)
    return window if isinstance(window, AIMDController) else None


def gated(
    controller: Optional[AIMDController], fn: Callable[..., _T], *args: Any, **kwargs: Any
) -> _T:
    """Run one transfer unit inside the AIMD window and feed its outcome back.

    Units are whole segments, files, or parts: a 429 or timeout halves the number of concurrent
    transfer threads, and a clean window of successes grows it again.
    """
    if controller is None:
        return fn(*args, **kwargs)
    controller.acquire()
    try:
        result = fn(*args, **kwargs)
    except GofileError as exc:
        if exc.code in THROTTLE_CODES:
            controller.release_throttle()
        else:
            controller.release_success()
        raise
    except BaseException:
        controller.release_success()
        raise
    if isinstance(result, dict) and result.get("ok") is False:
        error = result.get("error")
        if isinstance(error, dict) and error.get("code") in THROTTLE_CODES:
            controller.release_throttle()
            return result
    controller.release_success()
    return result
