"""Execution of one queued download job."""

from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.jobs.journal import Journal

from .model import _Cancellation, _Client


def _execute_job(
    state: dict[str, Any],
    client: _Client,
    journal: Journal,
    signal: _Cancellation,
    password: Optional[str],
    binding: str,
) -> dict[str, Any]:
    previous = client.cancel_event
    try:
        client.cancel_event = signal
        state.update(status="running", account_binding=binding, attempts=state["attempts"] + 1)
        journal.write(state)
        files = client.download(
            state["code"],
            state["out"],
            workers=state["workers"],
            verify=state["verify"],
            password=password,
            **state["selection"],
        )
        failed = sum(f.get("ok") is not True for f in files)
        state.update(
            status="cancelled" if signal.is_set() else "failed" if failed else "done",
            summary={"total": len(files), "failed": failed},
        )
        journal.write(state)
    except BaseException:
        state.update(status="interrupted")
        try:
            journal.write(state)
        except (GofileError, OSError):
            # Best effort only: never replace the authoritative transfer/interrupt
            # exception with a secondary failure to record it.
            pass
        raise
    finally:
        client.cancel_event = previous
    return state
