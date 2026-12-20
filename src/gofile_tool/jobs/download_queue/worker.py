"""Foreground polling worker for a durable download queue.

A worker holds a queue-scoped process lock, processes queued jobs once, and stops cooperatively
between drain cycles. Failed and interrupted jobs require an explicit `run` or `drain --resume`.
"""

import math
import threading
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore

from .model import _Client
from .queue import DownloadQueue


def run_worker(
    queue: DownloadQueue,
    client: _Client,
    stop: threading.Event,
    *,
    poll_interval: float = 5.0,
) -> dict[str, Any]:
    """Run one foreground queue worker until signalled; never retry failed jobs implicitly."""
    if not math.isfinite(poll_interval) or poll_interval <= 0:
        raise GofileError("INVALID_INPUT", "worker poll interval must be finite and positive")
    if not isinstance(client.token, str) or not client.token:
        raise GofileError("AUTH_REQUIRED", "Queue execution requires an explicit account token")
    totals = {"total": 0, "completed": 0, "failed": 0}
    # This lock is distinct from the queue index lock, so enqueuers remain usable.
    with SafeStore(queue.root, {"name": "queue-worker"}):
        while not stop.is_set():
            for job in queue.list():
                if stop.is_set():
                    break
                if job["status"] != "queued":
                    continue
                result = queue.run(job["id"], client)
                totals["total"] += 1
                totals["completed" if result["status"] == "done" else "failed"] += 1
            if not stop.is_set():
                stop.wait(poll_interval)
    return {**totals, "status": "stopped"}
