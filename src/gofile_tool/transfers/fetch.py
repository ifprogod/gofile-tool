"""Retry wrapper for read-only remote fetches (never used for mutations).

Range and manifest reads used to fail on the first transient store error. They now
share one policy with the main download path: replay while the failure is provably
transient (HTTP 429/5xx or a connection-level `requests` error), honour `Retry-After`,
and stop at the client's `--retries` budget. Integrity failures, access errors,
deadlines and cancellation are never replayed.
"""

from typing import Any, Callable, Optional, TypeVar

import requests

from gofile_tool.api.transport import network_failure_message
from gofile_tool.errors import GofileError

T = TypeVar("T")

NON_RETRYABLE_CODES = frozenset({"DEADLINE", "CANCELLED"})


class FetchState:
    """Per-attempt scratch space; the fetcher records the response `Retry-After`."""

    __slots__ = ("retry_after",)

    def __init__(self) -> None:
        self.retry_after: Optional[str] = None


def fetch_with_retries(
    client: Any,
    end: float,
    fetch: Callable[[FetchState], T],
    what: str,
) -> T:
    """Run `fetch(state)` and replay it while failures are transient.

    `fetch` must raise a retryable `GofileError` for HTTP 429/5xx; any
    `requests.RequestException` is converted to a retryable `NETWORK_ERROR` here.
    """
    attempt = 0
    while True:
        state = FetchState()
        try:
            return fetch(state)
        except requests.RequestException as exc:
            error = GofileError(
                "NETWORK_ERROR",
                f"{what} failed: {network_failure_message(exc)}",
                retryable=True,
            )
        except GofileError as exc:
            if not exc.retryable or exc.code in NON_RETRYABLE_CODES:
                raise
            error = exc
        budget = getattr(client, "retries", 0)
        pause = getattr(client, "pause", None)
        if attempt >= budget or pause is None:
            raise error
        pause(attempt, end, state.retry_after)
        attempt += 1


def transient_status_error(status: int, what: str) -> GofileError:
    """Classify a store HTTP status: 429/5xx are retryable, everything else is not."""
    if status == 429 or status >= 500:
        return GofileError(
            "RATE_LIMIT" if status == 429 else "NETWORK_ERROR",
            f"{what} failed with HTTP {status}",
            retryable=True,
            http_status=status,
        )
    if status in (401, 403):
        # The store refused the request (expired or foreign link): an access error,
        # matching the main download path and the API transport.
        return GofileError("ACCESS_DENIED", f"{what} denied with HTTP {status}", http_status=status)
    if status in (404, 410):
        return GofileError("NOT_FOUND", f"{what} not found with HTTP {status}", http_status=status)
    return GofileError("NETWORK_ERROR", f"{what} failed with HTTP {status}", http_status=status)
