"""Durable directory upload job orchestration."""

import os
from dataclasses import replace
from typing import Any, Callable, Optional, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.jobs.journal import open_journal

from .common import _JobRun, _UploadTreeClient
from .ledger import _checkpoint, _validate_history, _verify_completed
from .parallel import run_parallel
from .prepare import prepare_job
from .sequential import run_sequential
from .state import load_state

MAX_UPLOAD_WORKERS = 256


def upload_tree(
    client: _UploadTreeClient,
    source: Union[str, os.PathLike[str]],
    destination: Optional[str],
    job_dir: Optional[Union[str, os.PathLike[str]]],
    *,
    resume: bool = False,
    workers: int = 1,
    reconcile: bool = False,
    journal_backend: str = "json",
    on_event: Optional[Callable[[dict[str, Any]], None]] = None,
    **selection: Any,
) -> dict[str, Any]:
    """Upload a directory tree into `destination`, journaled for resume without replay."""
    client.require_owner()
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_UPLOAD_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"upload workers must be 1..{MAX_UPLOAD_WORKERS}")
    job = prepare_job(client, source, destination, job_dir, workers=workers, **selection)
    if on_event:
        on_event(
            {
                "event": "upload_start",
                "total_files": job.plan["total"],
                "total_bytes": job.plan["total_bytes"],
            }
        )
    if resume and reconcile:
        from gofile_tool.jobs.reconcile import reconcile_upload_job

        reconcile_upload_job(cast(Any, client), job.job, apply=True, _end=job.end)

    results: list[dict[str, Any]] = []
    with open_journal(job.job, backend=journal_backend) as journal:
        state = load_state(journal, job, resume=resume)
        run = _JobRun(
            client=client,
            workers=workers,
            root=job.root,
            end=job.end,
            plan=job.plan,
            state=state,
            journal=journal,
            results=results,
            on_event=on_event,
        )
        try:
            _validate_history(state, job.prepared)
            # The ledger now carries every digest this job needs; a resumed job must not keep the
            # second copy of them in memory.
            job = replace(job, prepared={})
            remote_root = client.info(job.destination, _end=job.end)["data"]
            if remote_root.get("type") != "folder":
                raise GofileError("INVALID_INPUT", "Upload destination must be a folder")
            for record in state["files"].values():
                if record["state"] == "done":
                    _verify_completed(client, record, job.end)
            if workers == 1:
                run_sequential(run)
            else:
                run_parallel(run)
        except (GofileError, OSError) as error:
            if isinstance(error, OSError):
                error = GofileError(
                    "FILESYSTEM_ERROR", "Job persistence failed; completion may be unknown"
                )
            return {
                "files": results,
                "total": job.plan["total"],
                "completed": len(results),
                "failed": 1,
                "inflight": state.get("inflight"),
                "error": error.as_dict(),
                "job_dir": str(job.job),
            }
        finally:
            _checkpoint(journal, state, force=True)
        if on_event:
            skipped = sum(1 for record in results if record.get("skipped"))
            on_event(
                {
                    "event": "upload_done",
                    "uploaded": len(results) - skipped,
                    "skipped": skipped,
                    "failed": 0,
                }
            )
        return {
            "files": results,
            "total": job.plan["total"],
            "completed": len(results),
            "failed": 0,
            "job_dir": str(job.job),
        }
