"""Shared types of the durable directory upload executor."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from gofile_tool.transfers.upload_plan import UploadPlan


class _UploadTreeClient(Protocol):
    token: Optional[str]
    deadline: float

    def require_owner(self) -> None:
        """Raise `AUTH_REQUIRED` unless the client holds an owner token."""
        ...

    def remaining(self, end: float) -> object:
        """Return the time left before the deadline `end`."""
        ...

    def info(self, code: str, *, _end: float) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...

    def request(self, method: str, path: str, *, end: float, json: object) -> dict[str, Any]:
        """Send one API request and return its decoded JSON payload."""
        ...

    def upload(
        self,
        path: Path,
        *,
        folder_id: str,
        _end: float,
        expected: Mapping[str, int],
    ) -> dict[str, Any]:
        """Upload one file into `folder_id` and verify it against `expected`."""
        ...


@dataclass
class _JobRun:
    """Mutable state of one journaled upload run, shared by both executors."""

    client: _UploadTreeClient
    workers: int
    root: Path
    end: float
    plan: UploadPlan
    state: dict[str, Any]
    journal: Any
    results: list[dict[str, Any]]
    on_event: Optional[Callable[[dict[str, Any]], None]] = None
