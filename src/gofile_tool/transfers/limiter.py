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

    def read_size(self, default: int = 1 << 20) -> int:
        """Return the stream read granularity for the current ceiling.

        Without a rate ceiling the default (1 MiB) keeps syscall overhead low.
        With a ceiling, every pacing slot carries one small read instead, so the
        wire sees evenly spaced bursts no larger than the slot rather than a
        full megabyte per slot.
        """
        return (64 << 10) if self.rate else default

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


class RequestLimiter:
    """Cooperative request scheduler: never exceed `rps` API requests per second.

    Slots are reserved at a steady interval (no jitter): this is the cooperative mode
    where the operator sets a ceiling the tool always stays under, not an evasion mode
    that scatters traffic to dodge a threshold.
    """

    def __init__(
        self,
        rps: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not isinstance(rps, (int, float)) or isinstance(rps, bool):
            raise GofileError("INVALID_INPUT", "max-rps must be a finite positive number")
        try:
            finite = math.isfinite(rps)
        except OverflowError:
            finite = False
        if not finite or rps <= 0:
            raise GofileError("INVALID_INPUT", "max-rps must be a finite positive number")
        self.interval = 1.0 / rps
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.next_slot = 0.0

    def acquire(self, end: Optional[float] = None, cancel: Optional[_CancelSignal] = None) -> None:
        """Wait for the next pacing slot before sending one request."""
        with self.lock:
            now = self.clock()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.interval
        while True:
            now = self.clock()
            if cancel is not None and cancel.is_set():
                raise GofileError("CANCELLED", "Transfer cancelled")
            if end is not None and now >= end:
                raise GofileError("DEADLINE", "Request pacing wait exceeded deadline")
            if now >= slot:
                return
            wait = min(0.1, slot - now)
            if end is not None:
                wait = min(wait, end - now)
            self.sleep(wait)
