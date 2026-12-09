"""Queue record schemas, bounds, and request validation."""

import os
import re
from pathlib import Path
from typing import Any, Optional, Protocol

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.transfers.limiter import _CancelSignal
from gofile_tool.transfers.planning import select_files

_ID = re.compile(r"[0-9a-f]{32}")


_STATES = {"queued", "running", "done", "failed", "interrupted", "cancelled"}


_BINDING = re.compile(r"[0-9a-f]{64}")


class _Client(Protocol):
    token: Optional[str]
    cancel_event: Optional[_CancelSignal]

    def download(self, code: str, outdir: str, **kwargs: Any) -> list[dict[str, Any]]:
        """Download a file or folder into `outdir` and return one record per file."""
        ...


class _Cancellation:
    def __init__(self, marker: Path, previous: Optional[_CancelSignal]) -> None:
        self.marker, self.previous = marker, previous

    def is_set(self) -> bool:
        """Report whether the job was cancelled or an outer signal is set."""
        return os.path.lexists(self.marker) or (
            self.previous is not None and self.previous.is_set()
        )


def _valid_binding(value: object) -> bool:
    return value is None or (isinstance(value, str) and _BINDING.fullmatch(value) is not None)


def _validate_identity(state: dict[str, Any], identifier: str) -> None:
    if (
        type(state.get("version")) is not int
        or state.get("version") != 1
        or state.get("kind") != "download-queue"
        or state.get("id") != identifier
        or not isinstance(state.get("status"), str)
        or state.get("status") not in _STATES
        or type(state.get("attempts")) is not int
        or state["attempts"] < 0
        or "account_binding" not in state
        or not _valid_binding(state["account_binding"])
    ):
        raise GofileError("INVALID_INPUT", "Invalid download job state")
    if normalize_code(state.get("code")) != state["code"]:
        raise GofileError("INVALID_INPUT", "Invalid download job code")


MAX_QUEUE_JOBS = 1_000_000


MAX_QUEUE_WORKERS = 1024


MAX_DRAIN_JOBS = 128


def _validate_jobs(jobs: int, action: str = "drain") -> None:
    """Apply the one `--jobs` bound shared by every queue action that accepts it."""
    if not isinstance(jobs, int) or isinstance(jobs, bool) or not 1 <= jobs <= MAX_DRAIN_JOBS:
        raise GofileError("INVALID_INPUT", f"{action} jobs must be 1..{MAX_DRAIN_JOBS}")


class _JobClientView:
    """Per-job client proxy isolating cooperative `cancel_event` across concurrent drain jobs."""

    def __init__(self, base: _Client) -> None:
        self._base = base
        self.token: Optional[str] = base.token
        self.cancel_event: Optional[_CancelSignal] = base.cancel_event

    def download(self, code: str, outdir: str, **kwargs: Any) -> list[dict[str, Any]]:
        """Run the base client's download with this job's cancellation view."""
        return self._base.download(code, outdir, **kwargs)


def _validate_options(state: dict[str, Any]) -> None:
    if (
        not isinstance(state.get("out"), str)
        or "\0" in state["out"]
        or not Path(state["out"]).is_absolute()
        or type(state.get("workers")) is not int
        or not 1 <= state["workers"] <= MAX_QUEUE_WORKERS
        or type(state.get("verify")) is not bool
        or not isinstance(state.get("selection"), dict)
        or set(state["selection"]) - {"include", "exclude", "min_size", "max_size", "max_files"}
        or any(
            state["selection"].get(k) is not None and not isinstance(state["selection"][k], str)
            for k in ("include", "exclude")
        )
    ):
        raise GofileError("INVALID_INPUT", "Invalid download job state")
    select_files([], **state["selection"])


def _validate(state: Optional[dict[str, Any]], identifier: str) -> dict[str, Any]:
    if state is None:
        raise GofileError("NOT_FOUND", "No download job found")
    _validate_identity(state, identifier)
    _validate_options(state)
    return state
