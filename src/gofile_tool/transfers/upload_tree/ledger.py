"""Durable mutation ledger: checkpoints, history validation, and remote verification."""

import time
from collections.abc import Mapping
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.jobs.journal import SQLiteJournal

from .common import _UploadTreeClient

JSON_CHECKPOINT_INTERVAL = 0.2


def _validate_history(state: Mapping[str, Any], prepared: Mapping[str, Mapping[str, Any]]) -> None:
    directories = state["directories"]
    for path, identifier in directories.items():
        normalize_code(identifier)
        if path and path.rpartition("/")[0] not in directories:
            raise GofileError("INVALID_INPUT", "Job directory ledger has an orphan")
    for path, record in state["files"].items():
        if (
            not isinstance(record, dict)
            or type(record.get("size")) is not int
            or any(record.get(key) != prepared[path][key] for key in ("sha256", "md5", "size"))
        ):
            raise GofileError("INVALID_INPUT", "Job file history is invalid")
        if record.get("state") not in ("pending", "done"):
            raise GofileError("INVALID_INPUT", "Unknown job file state")
        if record["state"] == "done":
            normalize_code(record.get("id"))


def _verify_completed(
    client: _UploadTreeClient,
    record: Mapping[str, Any],
    end: float,
) -> None:
    """Check a file the ledger marks done against its remote metadata.

    `_validate_history` has already matched `record` against the digests computed from the
    source, so the ledger entry is the expected size and MD5.
    """
    remote = client.info(normalize_code(record["id"]), _end=end)["data"]
    remote_size = remote.get("size")
    if (
        remote.get("id") != record["id"]
        or remote.get("type") != "file"
        or not isinstance(remote_size, int)
        or isinstance(remote_size, bool)
        or remote_size != record["size"]
        or remote.get("md5") != record["md5"]
        or remote.get("canAccess") is False
        or remote.get("isFrozen")
    ):
        raise GofileError("INTEGRITY_ERROR", "Completed remote file no longer verifies")


def _checkpoint(
    journal: Any,
    state: Mapping[str, Any],
    *,
    file_done: Optional[tuple[str, str]] = None,
    dir_done: Optional[tuple[str, str]] = None,
    force: bool = False,
) -> None:
    """Persist progress.

    The SQLite journal records one row per event. The JSON journal rewrites and fsyncs the whole
    document, so it is flushed at most every `JSON_CHECKPOINT_INTERVAL` seconds (plus once more when
    the job ends); an interrupted job resumes from a checkpoint at most that far behind.
    """
    if isinstance(journal, SQLiteJournal):
        if dir_done is not None:
            journal.mark_directory(dir_done[0], dir_done[1], state.get("inflight"))
        elif file_done is not None:
            journal.mark_file_done(file_done[0], file_done[1], state.get("inflight"))
        else:
            journal.mark_inflight(state.get("inflight"))
        return
    now = time.monotonic()
    last = getattr(journal, "_gft_last_write", None)
    if not force and last is not None and now - last < JSON_CHECKPOINT_INTERVAL:
        journal._gft_dirty = True
        return
    if force and not getattr(journal, "_gft_dirty", False):
        return
    journal.write(state)
    journal._gft_last_write = now
    journal._gft_dirty = False


def _create_folder_remote(client: _UploadTreeClient, parent_id: str, name: str, end: float) -> str:
    response = client.request(
        "POST",
        "/contents/createFolder",
        end=end,
        json={"parentFolderId": normalize_code(parent_id), "folderName": name, "public": False},
    )
    folder_data = response.get("data")
    if not isinstance(folder_data, dict):
        raise GofileError("SCHEMA_ERROR", "Folder creation response is malformed")
    folder = folder_data.get("id")
    if not isinstance(folder, str) or not folder:
        raise GofileError("SCHEMA_ERROR", "Folder creation response has no ID")
    return normalize_code(folder)
