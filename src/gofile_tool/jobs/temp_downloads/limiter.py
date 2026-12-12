"""Run signalling and payload accounting for temporary downloads."""

import argparse
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from gofile_tool.errors import GofileError
from gofile_tool.transfers.limiter import BandwidthLimiter, _CancelSignal


class _RunSignal:
    def __init__(self, deadline: float) -> None:
        self.end = deadline
        self.event = threading.Event()

    def is_set(self) -> bool:
        """Report whether the run was signalled to stop or its deadline passed."""
        return self.event.is_set() or time.monotonic() >= self.end


class _PayloadLimiter(BandwidthLimiter):
    """Share payload accounting and rate scheduling across independent clients.

    `consume` runs after an HTTP chunk has arrived, so admitted bytes are bounded while observed
    payload can exceed the budget by in-flight chunks. Wire overhead, metadata, and browser traffic
    are not measured by this counter.
    """

    def __init__(self, args: argparse.Namespace, root: Path, signal: _RunSignal) -> None:
        super().__init__(args.limit_rate)
        self.maximum: Optional[int] = args.max_bytes
        self.root, self.signal = root, signal
        self.minimum_free: int = args.min_free_bytes
        self.observed = 0
        self.admitted = 0
        self.account_lock = threading.Lock()

    def consume(self, amount: int, end: float, cancel: Optional[_CancelSignal] = None) -> None:
        """Charge `amount` against the budget and free-space margin, then pace it."""
        with self.account_lock:
            self.observed += amount
            if self.maximum is not None and self.admitted + amount > self.maximum:
                self.signal.event.set()
                raise GofileError("BUDGET_EXCEEDED", "Payload budget exceeded")
            if shutil.disk_usage(self.root).free < self.minimum_free + amount:
                self.signal.event.set()
                raise GofileError("INSUFFICIENT_SPACE", "Temporary storage safety margin reached")
            self.admitted += amount
        super().consume(amount, min(end, self.signal.end), cancel)

    def exhausted(self) -> bool:
        """Report whether the payload budget has been fully admitted."""
        with self.account_lock:
            return self.maximum is not None and self.admitted >= self.maximum
