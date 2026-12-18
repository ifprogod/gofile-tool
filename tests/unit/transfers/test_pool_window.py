"""`windowed_map` keeps a bounded number of futures in flight and preserves order."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import pytest

from gofile_tool.transfers.pool import windowed_map


class _CountingPool(ThreadPoolExecutor):
    """A pool that counts how many units were submitted."""

    def __init__(self, workers: int) -> None:
        super().__init__(max_workers=workers)
        self.submitted = 0

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        self.submitted += 1
        return super().submit(fn, *args, **kwargs)


def test_windowed_map_never_queues_more_than_its_window() -> None:
    pool = _CountingPool(2)
    results = windowed_map(pool, lambda value: value * 2, range(50), 2)
    assert next(results) == 0
    # Two workers and a window of four results each: while the consumer holds the first result,
    # nothing beyond the window is queued, although 42 items are still to come.
    assert pool.submitted == 8
    assert list(results) == [value * 2 for value in range(1, 50)]
    pool.shutdown()


def test_windowed_map_propagates_the_failing_item_in_order() -> None:
    def unit(value: int) -> int:
        if value == 3:
            raise ValueError("boom")
        return value

    pool = _CountingPool(2)
    seen: list[int] = []
    with pytest.raises(ValueError, match="boom"):
        # extend (not list()) keeps the results yielded before the failure.
        seen.extend(windowed_map(pool, unit, range(20), 2))
    pool.shutdown(wait=True, cancel_futures=True)
    assert seen == [0, 1, 2]


def test_windowed_map_accepts_a_zero_worker_budget() -> None:
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert list(windowed_map(pool, str, [1, 2, 3], 0)) == ["1", "2", "3"]
