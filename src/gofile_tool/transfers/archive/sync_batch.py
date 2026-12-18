"""How one batch of finished tar members is made durable before it is published."""

import os
import sys
import time
from collections.abc import Sequence
from typing import Callable

# Linux `sync(2)` waits for I/O completion, so one call gives every file of a batch the same
# guarantee as `fsync` on each of them (see the sync(2) manual page). Elsewhere every member is
# synced on its own.
_SYSTEM_SYNC = sys.platform.startswith("linux")

# How much slower than syncing the members one by one a system sync may become before it is
# dropped for the rest of the archive.
_SYSTEM_SYNC_SLACK = 4.0


def batch_syncer() -> Callable[[Sequence[int]], None]:
    """Return the function that makes the temporary descriptors of one batch durable.

    The first batch syncs its members one by one, so a small archive never flushes the whole
    system. Where one system sync is available, the next batch times it against the measured
    per-member cost and keeps whichever is cheaper. A batch of one file is always synced on its
    own, and a system sync that later costs far more than the members would is dropped.
    """
    mode = "first"
    member_sync_cost = 0.0

    def sync(fds: Sequence[int]) -> None:
        nonlocal mode, member_sync_cost
        if not fds:
            return
        if mode in ("probe", "system") and len(fds) > 1:
            if mode == "probe":
                # The first system sync also flushes what was already dirty (the archive itself,
                # for one); the second one shows what a batch costs in steady state.
                os.sync()
            started = time.monotonic()
            os.sync()
            elapsed = time.monotonic() - started
            estimate = member_sync_cost * len(fds)
            if mode == "probe":
                mode = "system" if elapsed <= estimate else "member"
            elif elapsed > estimate * _SYSTEM_SYNC_SLACK:
                mode = "member"
            return
        started = time.monotonic()
        for fd in fds:
            os.fsync(fd)
        if mode == "first":
            member_sync_cost = (time.monotonic() - started) / len(fds)
            mode = "probe" if _SYSTEM_SYNC else "member"

    return sync
