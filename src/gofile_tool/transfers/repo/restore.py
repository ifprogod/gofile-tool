"""Snapshot restore into a local directory."""

import hashlib
import io
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code, safe_destination
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.crypto import decrypt_stream
from gofile_tool.transfers.signing import verify_manifest

from .common import CHUNK_SUFFIX, MAX_REPO_WORKERS, SNAPSHOT_SUFFIX, _open_or_verify_repo
from .objects import _list_folder_all, _read_remote_bytes
from .snapshots import _decode_snapshot_doc


def _choose_snapshot(snap_files: dict[str, Any], snapshot_id: str) -> str:
    """Resolve `snapshot_id` (or `'latest'`) to a concrete snapshot file name."""
    chosen_name: Optional[str] = None
    if snapshot_id == "latest":
        snap_names = sorted(nm for nm in snap_files if nm.endswith(SNAPSHOT_SUFFIX))
        if snap_names:
            chosen_name = snap_names[-1]
    else:
        cand = f"{snapshot_id}{SNAPSHOT_SUFFIX}"
        if cand in snap_files:
            chosen_name = cand
    if chosen_name is None:
        raise GofileError("NOT_FOUND", f"Snapshot not found: {snapshot_id}")
    return chosen_name


def _restore_snap_files(
    snap_doc: dict[str, Any], cache_dir: Path, dest_root: Path
) -> tuple[int, int]:
    """Materialize snapshot directories and files from verified cached chunks."""
    for drel in snap_doc.get("directories", []):
        parts = [component(p) for p in Path(drel).parts if p not in ("", ".")]
        if parts:
            safe_destination(dest_root, {"name": parts[-1], "_parts": parts[:-1]}).mkdir(
                parents=True, exist_ok=True
            )

    restored_files = 0
    restored_bytes = 0
    for fentry in snap_doc.get("files", []):
        rel = str(fentry["path"])
        parts = [component(p) for p in Path(rel).parts if p not in ("", ".")]
        fmeta = {"name": parts[-1], "_parts": parts[:-1]}
        target_path = safe_destination(dest_root, fmeta)
        if target_path.exists():
            raise GofileError("COLLISION", f"Restore destination already exists: {target_path}")
        fsha = hashlib.sha256()
        written = 0
        with SafeStore(dest_root, fmeta) as store:
            with store.open(".part", "wb") as out_fh:
                for cref in fentry.get("chunks", []):
                    c_bytes = (cache_dir / str(cref["sha256"])).read_bytes()
                    fsha.update(c_bytes)
                    out_fh.write(c_bytes)
                    written += len(c_bytes)
                out_fh.flush()
                os.fsync(out_fh.fileno())
            if written != int(fentry["size"]) or fsha.hexdigest() != fentry["sha256"]:
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", f"Restored file failed SHA-256: {rel}")
            store.commit()
        os.chmod(target_path, int(fentry.get("mode") or 0o644) & 0o777)
        restored_files += 1
        restored_bytes += written
    return restored_files, restored_bytes


def repo_restore(
    client: Any,
    folder_id: str,
    snapshot_id: str,
    outdir: Union[str, os.PathLike[str]],
    *,
    passphrase: Optional[str] = None,
    verify_pubkey: Optional[str] = None,
    workers: int = 8,
) -> dict[str, Any]:
    """Restore `snapshot_id` (or `'latest'`) into `outdir` with full chunk & file SHA-256 checks."""
    if type(workers) is not int or not 1 <= workers <= MAX_REPO_WORKERS:
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_REPO_WORKERS}")
    client.require_owner()
    dest_root = Path(outdir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + float(getattr(client, "deadline", 3600))

    cfg, obj_folder_id, snap_folder_id, _ = _open_or_verify_repo(
        client, normalize_code(folder_id), end
    )
    repo_encrypted = bool(cfg.get("encrypted"))
    if repo_encrypted and not passphrase:
        raise GofileError("AUTH_REQUIRED", "Encrypted repository requires passphrase (`--key-env`)")

    _, snap_files = _list_folder_all(client, snap_folder_id, end)
    chosen_name = _choose_snapshot(snap_files, snapshot_id)

    snap_doc = _decode_snapshot_doc(
        _read_remote_bytes(client, snap_files[chosen_name], end), passphrase
    )
    if verify_pubkey:
        verify_manifest(snap_doc, verify_pubkey)

    _, obj_files = _list_folder_all(client, obj_folder_id, end)
    needed_shas: set[str] = {
        str(cref["sha256"])
        for fentry in snap_doc.get("files", [])
        for cref in fentry.get("chunks", [])
    }

    with tempfile.TemporaryDirectory(prefix="gft-repo-cache-", dir=str(dest_root)) as cache_str:
        cache_dir = Path(cache_str)
        os.chmod(cache_dir, 0o700)
        errors: list[BaseException] = []
        lock = threading.Lock()

        def fetch_chunk(c_sha: str) -> None:
            """Download one chunk object, verify it, and keep the first failure."""
            if errors:
                return
            obj_meta = obj_files.get(f"{c_sha}{CHUNK_SUFFIX}")
            if obj_meta is None:
                with lock:
                    errors.append(
                        GofileError("INTEGRITY_ERROR", f"Missing repository chunk: {c_sha}")
                    )
                return
            try:
                raw = gated(controller, _read_remote_bytes, client, obj_meta, end)
                if repo_encrypted:
                    plain_out = io.BytesIO()
                    decrypt_stream(io.BytesIO(raw), plain_out, passphrase=passphrase)
                    plain = plain_out.getvalue()
                else:
                    plain = raw
                if hashlib.sha256(plain).hexdigest() != c_sha:
                    raise GofileError("INTEGRITY_ERROR", f"Corrupt repository chunk: {c_sha}")
                (cache_dir / c_sha).write_bytes(plain)
            except BaseException as exc:
                with lock:
                    if not errors:
                        errors.append(exc)

        if needed_shas:
            controller = transfer_window(client, min(workers, len(needed_shas)), fresh=True)
            with ThreadPoolExecutor(max_workers=min(workers, len(needed_shas))) as pool:
                list(pool.map(fetch_chunk, sorted(needed_shas)))
        if errors:
            raise errors[0]

        restored_files, restored_bytes = _restore_snap_files(
            snap_doc, cache_dir, dest_root
        )

    return {
        "ok": True,
        "snapshot_id": snap_doc.get("snapshot_id"),
        "outdir": str(dest_root),
        "restored_files": restored_files,
        "restored_bytes": restored_bytes,
        "unique_chunks_fetched": len(needed_shas),
        "verified": True,
    }
