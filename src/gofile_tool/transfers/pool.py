"""Bounded submission to a thread pool."""

from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, TypeVar

_T = TypeVar("_T")
_R = TypeVar("_R")

# How many finished results may wait for an earlier one before submission pauses.
_WINDOW_FACTOR = 4


def windowed_map(
    pool: ThreadPoolExecutor, fn: Callable[[_T], _R], items: Iterable[_T], workers: int
) -> Iterator[_R]:
    """Yield `fn(item)` for every item in order, with at most `workers * 4` futures in flight.

    `Executor.map` queues one future per item up front, which costs a few hundred bytes per item
    before any work starts, so a job with a million files would spend hundreds of megabytes on
    futures alone. Results still arrive in order, and an exception propagates from the item that
    raised it, exactly as with `Executor.map`.
    """
    window = max(1, workers * _WINDOW_FACTOR)
    queued: deque[Future[_R]] = deque()
    for item in items:
        queued.append(pool.submit(fn, item))
        if len(queued) >= window:
            yield queued.popleft().result()
    while queued:
        yield queued.popleft().result()
