"""Request validation, upload planning, content hashing, and job binding."""

import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import hashes, open_source, unchanged
from gofile_tool.transfers.upload_plan import UploadPlan, plan_upload

from .common import _UploadTreeClient

MAX_DURABLE_FILES = 10_000_000


@dataclass(frozen=True)
class _PreparedJob:
    """Immutable inputs of one upload job, fixed before its journal is opened."""

    root: Path
    job: Path
    destination: str
    end: float
    plan: UploadPlan
    prepared: dict[str, dict[str, Any]]
    binding: str


def prepare_job(
    client: _UploadTreeClient,
    source: Union[str, os.PathLike[str]],
    destination: Optional[str],
    job_dir: Optional[Union[str, os.PathLike[str]]],
    *,
    workers: int,
    **selection: Any,
) -> _PreparedJob:
    """Validate the request, plan the tree, hash every file, and bind the job."""
    if not destination:
        raise GofileError(
            "INVALID_INPUT",
            "A destination folder ID is required for recursive upload (--folder-id)",
        )
    destination = normalize_code(destination)
    if not job_dir or not Path(source).is_dir():
        raise GofileError(
            "INVALID_INPUT", "Directory upload requires a source directory and --job-dir"
        )
    root, job = Path(source).absolute(), Path(job_dir).resolve()
    if job == root.resolve() or root.resolve() in job.parents:
        raise GofileError("INVALID_INPUT", "Job directory must be outside the upload source")
    end = time.monotonic() + client.deadline
    plan = plan_upload(root, recursive=True, **selection)
    if plan["total"] > MAX_DURABLE_FILES:
        raise GofileError(
            "INVALID_INPUT", f"A durable upload job is limited to {MAX_DURABLE_FILES} files"
        )

    def _hash_item(item: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        with open_source(root / item["path"]) as stream:
            expected = cast(dict[str, int], dict(item["source_identity"], size=item["size"]))
            unchanged(stream, expected)
            digest = hashes(stream, end, client.remaining)
            unchanged(stream, expected)
        return str(item["path"]), dict(digest, size=item["size"], state="pending")

    prepared: dict[str, dict[str, Any]] = {}
    if workers > 1 and len(plan["files"]) > 1:
        hash_workers = min(workers, os.cpu_count() or 4, 32, len(plan["files"]))
        with ThreadPoolExecutor(max_workers=hash_workers) as hash_pool:
            for p_rel, rec_val in hash_pool.map(_hash_item, plan["files"]):
                prepared[p_rel] = rec_val
    else:
        for item in plan["files"]:
            p_rel, rec_val = _hash_item(item)
            prepared[p_rel] = rec_val
    binding = hashlib.sha256(
        json.dumps(
            {
                "source": str(root),
                "destination": destination,
                "plan": plan,
                "account": hashlib.sha256(cast(str, client.token).encode()).hexdigest(),
                "hashes": prepared,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return _PreparedJob(
        root=root,
        job=job,
        destination=destination,
        end=end,
        plan=plan,
        prepared=prepared,
        binding=binding,
    )
