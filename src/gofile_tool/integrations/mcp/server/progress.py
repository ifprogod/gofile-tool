"""Opt-in MCP progress notifications for the transfer tools (start, 10% milestones, done).

The emitter reads the shared transfer telemetry session (the same journal the TUI panel
uses), so download and upload milestones reflect real bytes without touching tool result
schemas. Every emit goes through an injectable `report` callable, which keeps the unit
tests free of a live MCP session and makes the "no credentials, no paths" rule obvious.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any, TypeVar

from gofile_tool import telemetry

T = TypeVar("T")

Report = Callable[..., Awaitable[None]]
Runner = Callable[[], Awaitable[T]]


class TransferProgress:
    """Emit start, 10% milestones, and completion for one transfer operation."""

    def __init__(
        self,
        report: Report,
        *,
        op: str,
        state: Callable[[], dict[str, Any]] | None = None,
        interval: float = 0.5,
    ) -> None:
        self._report = report
        self._op = op
        self._state = state if state is not None else telemetry.live_progress
        self._interval = interval
        self._total: int | None = None
        self._live = 0
        self._decile = 0

    async def start(self) -> None:
        """Emit the start notification, adopting the session total when already visible."""
        self._adopt(self._state())
        await self._report(0, self._total, f"{self._op} start")

    async def tick(self) -> None:
        """Adopt fresh state and emit the next 10% milestone when one is crossed."""
        self._adopt(self._state())
        if not self._total:
            return
        decile = min(10, (self._live * 10) // self._total)
        if decile > self._decile and self._live > 0:
            self._decile = decile
            await self._report(self._live, self._total, f"{self._op} {decile * 10}%")

    async def finish(self) -> None:
        """Emit completion with the final byte count; a vanished session keeps the totals."""
        snapshot = self._state()
        if snapshot.get("op") == self._op:
            self._adopt(snapshot)
        total = self._total if self._total is not None else self._live
        await self._report(total, self._total, f"{self._op} complete")

    def _adopt(self, snapshot: dict[str, Any]) -> None:
        if snapshot.get("op") == self._op and snapshot.get("total"):
            self._total = int(snapshot["total"])
            self._live = int(snapshot.get("live") or 0)

    async def pump(self) -> None:
        """Poll telemetry until cancelled; the surrounding context manager owns the task."""
        while True:
            await self.tick()
            await asyncio.sleep(self._interval)


@asynccontextmanager
async def transfer_progress(
    context: Any, *, op: str, interval: float = 0.5
) -> AsyncIterator[TransferProgress]:
    """Emit start, milestones, and completion around one transfer tool invocation."""
    emitter = TransferProgress(context.report_progress, op=op, interval=interval)
    await emitter.start()
    task = asyncio.create_task(emitter.pump())
    try:
        yield emitter
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await emitter.finish()


async def run_with_transfer_progress(
    context: Any | None,
    enabled: bool,
    op: str,
    run: Runner[T],
) -> T:
    """Run `run()`; wrap it with progress notifications only when enabled with a context."""
    if not enabled or context is None:
        return await run()
    async with transfer_progress(context, op=op):
        return await run()
