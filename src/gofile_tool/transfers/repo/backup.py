"""Repository initialisation and incremental backup."""

import hashlib
import io
import json
import os
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import open_source
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.crypto import encrypt_stream
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_buffer
from gofile_tool.transfers.signing import SIGNATURE_FIELD, sign_manifest
from gofile_tool.transfers.upload_plan import UploadPlan, plan_upload

from .common import (
    CHUNK_SUFFIX,
    DEFAULT_AVG_CHUNK,
    DEFAULT_MAX_CHUNK,
    DEFAULT_MIN_CHUNK,
    MAX_REPO_WORKERS,
    OBJECTS_DIR_NAME,
    REPO_CONFIG_NAME,
    SNAPSHOT_SUFFIX,
    SNAPSHOTS_DIR_NAME,
    _open_or_verify_repo,
)
from .fastcdc import fastcdc_chunks
from .objects import _list_folder_all, _read_remote_bytes
from .snapshots import _encode_snapshot_doc


def repo_init(
    client: Any,
    folder_id: str,
    *,
    encrypted: bool = False,
) -> dict[str, Any]:
    """Initialize a FastCDC content-addressed backup repository inside `folder_id`."""
    client.require_owner()
    root_id = normalize_code(folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    dirs, files = _list_folder_all(client, root_id, end)
    if REPO_CONFIG_NAME in files:
        cfg = json.loads(_read_remote_bytes(client, files[REPO_CONFIG_NAME], end).decode("utf-8"))
        return {
            "ok": True,
            "folder_id": root_id,
            "already_initialized": True,
            "encrypted": bool(cfg.get("encrypted")),
            "objects_folder_id": dirs.get(OBJECTS_DIR_NAME),
            "snapshots_folder_id": dirs.get(SNAPSHOTS_DIR_NAME),
        }

    obj_id = dirs.get(OBJECTS_DIR_NAME) or normalize_code(
        client.manage("mkdir", root_id, value=OBJECTS_DIR_NAME)["data"]["id"]
    )
    snap_id = dirs.get(SNAPSHOTS_DIR_NAME) or normalize_code(
        client.manage("mkdir", root_id, value=SNAPSHOTS_DIR_NAME)["data"]["id"]
    )
    cfg_payload = {
        "repo_version": 1,
        "encrypted": bool(encrypted),
        "created_at": int(time.time()),
    }
    raw = json.dumps(cfg_payload, indent=2).encode("utf-8")
    _upload_raw_buffer(client, raw, REPO_CONFIG_NAME, root_id, end, _can_stream_directly(client))
    return {
        "ok": True,
        "folder_id": root_id,
        "already_initialized": False,
        "encrypted": bool(encrypted),
        "objects_folder_id": obj_id,
        "snapshots_folder_id": snap_id,
    }


def _chunk_source_files(
    src_root: Path,
    plan: UploadPlan,
    known_chunks: set[str],
    repo_encrypted: bool,
    passphrase: Optional[str],
    min_chunk: int,
    avg_chunk: int,
    max_chunk: int,
) -> tuple[dict[str, bytes], list[dict[str, Any]], int, int, int]:
    """Chunk every planned file; dedup against known chunks and queue unseen payloads.

    Returns `(pending_uploads, file_entries, deduped_chunks, deduped_bytes,
    uploaded_plain_bytes)`.
    """
    pending_uploads: dict[str, bytes] = {}
    file_entries: list[dict[str, Any]] = []
    deduped_chunks = 0
    deduped_bytes = 0
    uploaded_plain_bytes = 0

    for item in plan["files"]:
        rel = str(item["path"])
        file_sha = hashlib.sha256()
        chunk_refs: list[dict[str, Any]] = []
        with open_source(src_root / rel) as fh:
            st = os.fstat(fh.fileno())
            mode = 0o755 if (st.st_mode & 0o111) else 0o644
            for chunk in fastcdc_chunks(
                fh, min_size=min_chunk, avg_size=avg_chunk, max_size=max_chunk
            ):
                file_sha.update(chunk)
                c_sha = hashlib.sha256(chunk).hexdigest()
                chunk_refs.append({"sha256": c_sha, "size": len(chunk)})
                if c_sha in known_chunks or c_sha in pending_uploads:
                    deduped_chunks += 1
                    deduped_bytes += len(chunk)
                else:
                    if repo_encrypted:
                        sink = io.BytesIO()
                        encrypt_stream(io.BytesIO(chunk), sink, passphrase=passphrase)
                        pending_uploads[c_sha] = sink.getvalue()
                    else:
                        pending_uploads[c_sha] = chunk
                    uploaded_plain_bytes += len(chunk)
        file_entries.append(
            {
                "path": rel,
                "size": int(item["size"]),
                "mode": mode,
                "sha256": file_sha.hexdigest(),
                "chunks": chunk_refs,
            }
        )
    return pending_uploads, file_entries, deduped_chunks, deduped_bytes, uploaded_plain_bytes


def repo_backup(
    client: Any,
    source_dir: Union[str, os.PathLike[str]],
    folder_id: str,
    *,
    tag: str = "",
    passphrase: Optional[str] = None,
    sign_private_key: Optional[str] = None,
    workers: int = 8,
    min_chunk: int = DEFAULT_MIN_CHUNK,
    avg_chunk: int = DEFAULT_AVG_CHUNK,
    max_chunk: int = DEFAULT_MAX_CHUNK,
    **selection: Any,
) -> dict[str, Any]:
    """Chunk `source_dir` via FastCDC, upload only unseen chunks, and publish a snapshot."""
    if type(workers) is not int or not 1 <= workers <= MAX_REPO_WORKERS:
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_REPO_WORKERS}")
    src_root = Path(source_dir).resolve()
    if not src_root.is_dir() or src_root.is_symlink():
        raise GofileError("INVALID_INPUT", "Backup source must be an existing directory")
    client.require_owner()
    root_id = normalize_code(folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 3600))

    cfg, obj_folder_id, snap_folder_id, _ = _open_or_verify_repo(client, root_id, end)
    repo_encrypted = bool(cfg.get("encrypted"))
    if repo_encrypted and not passphrase:
        raise GofileError("AUTH_REQUIRED", "Encrypted repository requires passphrase (`--key-env`)")
    if not repo_encrypted and passphrase:
        raise GofileError("INVALID_INPUT", "Passphrase supplied for an unencrypted repository")

    _, existing_objects = _list_folder_all(client, obj_folder_id, end)
    known_chunks: set[str] = {
        nm[: -len(CHUNK_SUFFIX)] for nm in existing_objects if nm.endswith(CHUNK_SUFFIX)
    }

    plan = plan_upload(src_root, recursive=True, **selection)
    (
        pending_uploads,
        file_entries,
        deduped_chunks,
        deduped_bytes,
        uploaded_plain_bytes,
    ) = _chunk_source_files(
        src_root,
        plan,
        known_chunks,
        repo_encrypted,
        passphrase,
        min_chunk,
        avg_chunk,
        max_chunk,
    )

    direct = _can_stream_directly(client)
    errors: list[BaseException] = []
    lock = threading.Lock()

    def push_chunk(kv: tuple[str, bytes]) -> None:
        """Upload one chunk object and keep the first failure."""
        if errors:
            return
        c_sha, payload = kv
        try:
            gated(
                controller,
                _upload_raw_buffer,
                client,
                payload,
                f"{c_sha}{CHUNK_SUFFIX}",
                obj_folder_id,
                end,
                direct,
            )
        except BaseException as exc:
            with lock:
                if not errors:
                    errors.append(exc)

    if pending_uploads:
        controller = transfer_window(client, min(workers, len(pending_uploads)), fresh=True)
        with ThreadPoolExecutor(max_workers=min(workers, len(pending_uploads))) as pool:
            list(pool.map(push_chunk, list(pending_uploads.items())))
    if errors:
        raise errors[0]

    now_ts = int(time.time())
    snap_id = f"{now_ts}-{secrets.token_hex(4)}"
    snapshot_doc: dict[str, Any] = {
        "snapshot_version": 1,
        "snapshot_id": snap_id,
        "created_at": now_ts,
        "tag": tag,
        "encrypted": repo_encrypted,
        "file_count": len(file_entries),
        "total_bytes": int(plan["total_bytes"]),
        "directories": list(plan["directories"]),
        "files": file_entries,
    }
    if sign_private_key:
        snapshot_doc = sign_manifest(snapshot_doc, sign_private_key)
    snap_bytes = _encode_snapshot_doc(snapshot_doc, passphrase if repo_encrypted else None)
    _upload_raw_buffer(
        client, snap_bytes, f"{snap_id}{SNAPSHOT_SUFFIX}", snap_folder_id, end, direct
    )

    return {
        "ok": True,
        "snapshot_id": snap_id,
        "tag": tag,
        "encrypted": repo_encrypted,
        "signed": SIGNATURE_FIELD in snapshot_doc,
        "file_count": len(file_entries),
        "total_bytes": int(plan["total_bytes"]),
        "uploaded_chunks": len(pending_uploads),
        "uploaded_plain_bytes": uploaded_plain_bytes,
        "deduped_chunks": deduped_chunks,
        "dedup_saved_bytes": deduped_bytes,
    }
