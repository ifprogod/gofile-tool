"""One aggregate byte scheduler shared by all workers of a client."""

import math
import threading
import time
from typing import Callable, Optional, Protocol

from gofile_tool.errors import GofileError


class _CancelSignal(Protocol):
    def is_set(self) -> bool:
        """Report whether cancellation has been requested."""
        ...


class BandwidthLimiter:
    """Shared byte scheduler that paces transfers and reports progress."""

    def __init__(
        self,
        rate: float = 0,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        if not isinstance(rate, (int, float)) or isinstance(rate, bool):
            raise GofileError("INVALID_INPUT", "Bandwidth rate must be finite and non-negative")
        try:
            finite = math.isfinite(rate)
        except OverflowError:
            finite = False
        if not finite or rate < 0:
            raise GofileError("INVALID_INPUT", "Bandwidth rate must be finite and non-negative")
        self.rate, self.clock, self.sleep = rate, clock, sleep
        self.progress_callback = progress_callback
        self.transferred_bytes = 0
        self.lock = threading.Lock()
        self.next_slot = 0.0

    def consume(self, amount: int, end: float, cancel: Optional[_CancelSignal] = None) -> None:
        """Pace `amount` bytes within the deadline, then count and report them."""
        if amount <= 0:
            return
        if self.rate:
            with self.lock:
                self.next_slot = max(self.clock(), self.next_slot) + amount / self.rate
                target = self.next_slot
            while True:
                now = self.clock()
                if cancel is not None and cancel.is_set():
                    raise GofileError("CANCELLED", "Transfer cancelled")
                if now >= end:
                    raise GofileError("DEADLINE", "Bandwidth wait exceeded deadline")
                if now >= target:
                    break
                self.sleep(min(0.1, target - now, end - now))
        # Count and report only bytes whose pacing wait completed: a cancelled or expired
        # wait must not leave progress claiming bytes the caller is about to discard.
        with self.lock:
            self.transferred_bytes += amount
            cumulative = self.transferred_bytes
        if self.progress_callback is not None:
            self.progress_callback(amount, cumulative)
