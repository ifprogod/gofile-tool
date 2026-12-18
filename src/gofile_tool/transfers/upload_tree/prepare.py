"""Request validation, upload planning, content hashing, and job binding."""

import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Union, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import hashes, open_source, unchanged
from gofile_tool.transfers.pool import windowed_map
from gofile_tool.transfers.upload_plan import UploadPlan, plan_upload

from .common import _UploadTreeClient

MAX_DURABLE_FILES = 10_000_000

# Containers larger than this are hashed piecewise; smaller ones go through the C encoder in one
# call, which is faster than walking them in Python.
_STREAMED_ENTRIES = 64


def _is_streamed(value: object) -> bool:
    """Report whether `value` is a container large enough to be hashed piecewise."""
    return isinstance(value, (dict, list)) and len(value) > _STREAMED_ENTRIES


def _feed_canonical(digest: Any, value: object, encode: Callable[[Any], str]) -> None:
    """Feed the bytes of `json.dumps(value, sort_keys=True)` into `digest` without building them.

    Only large containers are walked, so per-file records still go through the C encoder in one
    call each, and the peak memory of binding a job stops growing with its file count. The bytes
    are exactly those of `json.dumps`, so a journal written by an earlier release still resumes.
    """
    if isinstance(value, dict) and any(_is_streamed(item) for item in value.values()):
        digest.update(b"{")
        for index, key in enumerate(sorted(value)):
            if index:
                digest.update(b", ")
            digest.update(encode(key).encode())
            digest.update(b": ")
            _feed_canonical(digest, value[key], encode)
        digest.update(b"}")
    elif isinstance(value, list) and len(value) > _STREAMED_ENTRIES:
        digest.update(b"[")
        for index, item in enumerate(value):
            if index:
                digest.update(b", ")
            _feed_canonical(digest, item, encode)
        digest.update(b"]")
    else:
        digest.update(encode(value).encode())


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
    expected_plan_hash = selection.pop("expected_plan_hash", None)
    plan = plan_upload(root, recursive=True, **selection)
    if expected_plan_hash is not None:
        from gofile_tool.transfers.plan_token import compute_plan_hash

        if compute_plan_hash(plan) != expected_plan_hash:
            raise GofileError(
                "INVALID_INPUT",
                "Source changed after --plan-token verification; "
                "re-run --dry-run --sign-plan and retry",
            )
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
            for p_rel, rec_val in windowed_map(hash_pool, _hash_item, plan["files"], hash_workers):
                prepared[p_rel] = rec_val
    else:
        for item in plan["files"]:
            p_rel, rec_val = _hash_item(item)
            prepared[p_rel] = rec_val
    digest = hashlib.sha256()
    _feed_canonical(
        digest,
        {
            "source": str(root),
            "destination": destination,
            "plan": plan,
            "account": hashlib.sha256(cast(str, client.token).encode()).hexdigest(),
            "hashes": prepared,
        },
        json.JSONEncoder(sort_keys=True).encode,
    )
    binding = digest.hexdigest()
    return _PreparedJob(
        root=root,
        job=job,
        destination=destination,
        end=end,
        plan=plan,
        prepared=prepared,
        binding=binding,
    )
