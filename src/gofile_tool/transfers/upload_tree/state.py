"""Job state: resume validation and initial ledger creation."""

from typing import Any, Optional

from gofile_tool.errors import GofileError

from .prepare import _PreparedJob


def load_state(
    journal: Any,
    job: _PreparedJob,
    *,
    resume: bool,
) -> dict[str, Any]:
    """Return the ledger to execute: a validated resumed one, or a freshly written one."""
    if not resume:
        # A new job only needs to know whether a journal exists; decoding a finished one just to
        # reject it would load its whole ledger for nothing.
        if journal.has_state():
            raise GofileError("COLLISION", "Job already exists; use --resume or a new directory")
        state = {
            "version": 1,
            "binding": job.binding,
            "directories": {"": job.destination},
            "files": job.prepared,
            "inflight": None,
        }
        journal.write(state)
        return state
    previous: Optional[dict[str, Any]] = journal.read()
    if previous is None or previous.get("binding") != job.binding:
        raise GofileError("INVALID_INPUT", "Job source, content, account or destination changed")
    directories = previous.get("directories")
    if (
        not isinstance(directories, dict)
        or directories.get("") != job.destination
        or set(directories) - {"", *job.plan["directories"]}
    ):
        raise GofileError("INVALID_INPUT", "Job directory ledger is invalid")
    if "inflight" not in previous or previous["inflight"] is not None:
        raise GofileError(
            "PARTIAL_FAILURE",
            "Uncertain mutation requires manual reconciliation (or --reconcile); no replay",
        )
    if not isinstance(previous.get("files"), dict) or set(previous["files"]) != set(job.prepared):
        raise GofileError("INVALID_INPUT", "Job file ledger is invalid")
    return previous
