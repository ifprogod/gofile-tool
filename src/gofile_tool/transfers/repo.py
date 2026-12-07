"""Content-Defined Chunking (`FastCDC`) deduplicated & encrypted backup repository (`gft repo`).

Implements Gear-hash variable-size Content-Defined Chunking (`FastCDC`), content-addressed
chunk storage (`objects/<sha256>.blk`), optional `GFTENC` encryption of both chunks and
snapshot metadata, immutable point-in-time snapshots (`snapshots/<id>.snap.json`),
bit-verified restore, and orphan garbage collection.
"""

import hashlib
import io
import json
import os
import secrets
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import (
    NameGuard,
    component,
    normalize_code,
    safe_destination,
    trusted_download_url,
)
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.crypto import MAGIC, MAGIC_V2, decrypt_stream, encrypt_stream
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_buffer
from gofile_tool.transfers.signing import SIGNATURE_FIELD, sign_manifest, verify_manifest
from gofile_tool.transfers.upload_plan import plan_upload

REPO_CONFIG_NAME = "gft-repo.json"
OBJECTS_DIR_NAME = "objects"
SNAPSHOTS_DIR_NAME = "snapshots"
CHUNK_SUFFIX = ".blk"
SNAPSHOT_SUFFIX = ".snap.json"

DEFAULT_MIN_CHUNK = 64 * 1024
DEFAULT_AVG_CHUNK = 256 * 1024
DEFAULT_MAX_CHUNK = 1024 * 1024
MAX_REPO_WORKERS = 128

_GEAR_TABLE: tuple[int, ...] = tuple(
    int.from_bytes(hashlib.sha256(f"GFT-FASTCDC-GEAR-{b}".encode("ascii")).digest()[:8], "big")
    for b in range(256)
)


def _mask_for_bits(bits: int) -> int:
    # Spread `bits` active 1-bits evenly across the upper 48 bits of a 64-bit Gear fingerprint:
    mask = 0
    step = max(1, 48 // max(1, bits))
    for i in range(bits):
        bit_pos = 63 - (i * step) % 56
        mask |= 1 << bit_pos
    return mask


def fastcdc_chunks(
    stream: BinaryIO,
    *,
    min_size: int = DEFAULT_MIN_CHUNK,
    avg_size: int = DEFAULT_AVG_CHUNK,
    max_size: int = DEFAULT_MAX_CHUNK,
) -> Iterator[bytes]:
    """Split `stream` into variable-length content-defined chunks via Gear-hash FastCDC."""
    if min_size < 1024 or avg_size < min_size or max_size < avg_size:
        raise GofileError(
            "INVALID_INPUT", "Invalid FastCDC bounds: require 1024 <= min <= avg <= max"
        )
    bits = max(2, avg_size.bit_length() - 1)
    mask_s = _mask_for_bits(bits + 1)
    mask_l = _mask_for_bits(max(1, bits - 1))
    gear = _GEAR_TABLE

    buf = bytearray()
    eof = False
    while True:
        while len(buf) < max_size and not eof:
            chunk = stream.read(max_size - len(buf))
            if not chunk:
                eof = True
                break
            buf.extend(chunk)
        n = len(buf)
        if n == 0:
            return
        if n <= min_size:
            yield bytes(buf)
            return

        limit_s = min(n, avg_size)
        fp = 0
        cut = n
        with memoryview(buf) as mv:
            for idx, b in enumerate(mv[min_size:limit_s], min_size + 1):
                fp = ((fp << 1) + gear[b]) & 0xFFFFFFFFFFFFFFFF
                if (fp & mask_s) == 0:
                    cut = idx
                    break
            if cut == n and limit_s < n:
                for idx, b in enumerate(mv[limit_s:n], limit_s + 1):
                    fp = ((fp << 1) + gear[b]) & 0xFFFFFFFFFFFFFFFF
                    if (fp & mask_l) == 0:
                        cut = idx
                        break

        out = bytes(buf[:cut])
        del buf[:cut]
        yield out


def _read_remote_bytes(client: Any, item: dict[str, Any], end: float) -> bytes:
    raw_inline = item.get("_inline_bytes")
    if isinstance(raw_inline, bytes):
        return raw_inline
    url = trusted_download_url(item.get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}
    out = bytearray()
    with client.session() as s:
        with s.get(
            url, headers=headers, stream=True, timeout=client.remaining(end), allow_redirects=True
        ) as r:
            if r.status_code != 200:
                raise GofileError("NETWORK_ERROR", f"Repo object HTTP {r.status_code}")
            for chunk in r.iter_content(1 << 20):
                client.remaining(end)
                if chunk:
                    client.limiter.consume(len(chunk), end, getattr(client, "cancel_event", None))
                    out.extend(chunk)
    return bytes(out)


def _list_folder_all(
    client: Any, folder_id: str, end: float
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Return `(subfolders_by_name, files_by_name)` for `folder_id`."""
    dirs: dict[str, str] = {}
    files: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    guard = NameGuard(client)
    page = 1
    while True:
        resp = client.info(normalize_code(folder_id), page=page, page_size=1000, _end=end)
        data = resp.get("data") or {}
        if data.get("type") != "folder":
            raise GofileError("INVALID_INPUT", "Repository target must be an owned Gofile folder")
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        fresh = 0
        for child in vals:
            cid = child.get("id")
            if not isinstance(cid, str) or cid in seen:
                continue
            seen.add(cid)
            fresh += 1
            if not guard.allows(child.get("name")):
                continue
            nm = str(child.get("name"))
            if child.get("type") == "folder":
                dirs.setdefault(nm, normalize_code(cid))
            elif child.get("type") == "file":
                files[nm] = child
        meta = resp.get("metadata") or {}
        if meta.get("hasNextPage") is False or fresh == 0 or len(children) < 1000:
            break
        page += 1
    return dirs, files


def _encode_snapshot_doc(doc: dict[str, Any], passphrase: Optional[str]) -> bytes:
    """Serialize a snapshot document, encrypting it when the repository is encrypted.

    Snapshot metadata (paths, sizes, per-file SHA-256, tags) is as sensitive as the
    chunks: in an encrypted repository it is stored as a `GFTENC` stream so that
    folder access alone does not reveal it.
    """
    raw = json.dumps(doc, indent=2).encode("utf-8")
    if not passphrase:
        return raw
    sink = io.BytesIO()
    encrypt_stream(io.BytesIO(raw), sink, passphrase=passphrase)
    return sink.getvalue()


def _decode_snapshot_doc(raw: bytes, passphrase: Optional[str]) -> dict[str, Any]:
    """Decode a snapshot document, decrypting `GFTENC01`/`GFTENC02` metadata when present.

    Plaintext documents written by earlier versions stay readable.
    """
    if raw.startswith(MAGIC) or raw.startswith(MAGIC_V2):
        if not passphrase:
            raise GofileError(
                "AUTH_REQUIRED", "Encrypted snapshot metadata requires passphrase (`--key-env`)"
            )
        sink = io.BytesIO()
        decrypt_stream(io.BytesIO(raw), sink, passphrase=passphrase)
        raw = sink.getvalue()
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise GofileError("SCHEMA_ERROR", "Snapshot document is not an object")
    return doc


def _require_passphrase_for_encrypted(cfg: dict[str, Any], passphrase: Optional[str]) -> None:
    """Fail closed: an encrypted repository never exposes metadata without its key."""
    if bool(cfg.get("encrypted")) and not passphrase:
        raise GofileError("AUTH_REQUIRED", "Encrypted repository requires passphrase (`--key-env`)")


def _open_or_verify_repo(
    client: Any, folder_id: str, end: float
) -> tuple[dict[str, Any], str, str, dict[str, dict[str, Any]]]:
    dirs, files = _list_folder_all(client, folder_id, end)
    cfg_item = files.get(REPO_CONFIG_NAME)
    if cfg_item is None or OBJECTS_DIR_NAME not in dirs or SNAPSHOTS_DIR_NAME not in dirs:
        raise GofileError(
            "NOT_FOUND",
            "Target folder is not an initialized gft repository; run `gft repo init` first",
        )
    cfg = json.loads(_read_remote_bytes(client, cfg_item, end).decode("utf-8"))
    if not isinstance(cfg, dict) or cfg.get("repo_version") != 1:
        raise GofileError("SCHEMA_ERROR", "Unsupported gft-repo.json version")
    return cfg, dirs[OBJECTS_DIR_NAME], dirs[SNAPSHOTS_DIR_NAME], files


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

    direct = _can_stream_directly(client)
    errors: list[BaseException] = []
    lock = threading.Lock()

    def push_chunk(kv: tuple[str, bytes]) -> None:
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
        controller = transfer_window(client, min(workers, len(pending_uploads)))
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


def repo_snapshots(
    client: Any, folder_id: str, *, passphrase: Optional[str] = None
) -> dict[str, Any]:
    """List all point-in-time snapshots stored in `folder_id`.

    An encrypted repository requires its passphrase: snapshot metadata is never
    listed without the key.
    """
    client.require_owner()
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    cfg, _, snap_folder_id, _ = _open_or_verify_repo(client, normalize_code(folder_id), end)
    _require_passphrase_for_encrypted(cfg, passphrase)
    _, snap_files = _list_folder_all(client, snap_folder_id, end)
    items: list[dict[str, Any]] = []
    for nm, meta in sorted(snap_files.items()):
        if not nm.endswith(SNAPSHOT_SUFFIX):
            continue
        doc = _decode_snapshot_doc(_read_remote_bytes(client, meta, end), passphrase)
        items.append(
            {
                "snapshot_id": doc.get("snapshot_id"),
                "created_at": doc.get("created_at"),
                "tag": doc.get("tag") or "",
                "file_count": doc.get("file_count", 0),
                "total_bytes": doc.get("total_bytes", 0),
                "signed": SIGNATURE_FIELD in doc,
            }
        )
    items.sort(key=lambda s: (int(s.get("created_at") or 0), str(s.get("snapshot_id") or "")))
    return {
        "ok": True,
        "folder_id": normalize_code(folder_id),
        "encrypted": bool(cfg.get("encrypted")),
        "count": len(items),
        "snapshots": items,
    }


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
            controller = transfer_window(client, min(workers, len(needed_shas)))
            with ThreadPoolExecutor(max_workers=min(workers, len(needed_shas))) as pool:
                list(pool.map(fetch_chunk, sorted(needed_shas)))
        if errors:
            raise errors[0]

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

    return {
        "ok": True,
        "snapshot_id": snap_doc.get("snapshot_id"),
        "outdir": str(dest_root),
        "restored_files": restored_files,
        "restored_bytes": restored_bytes,
        "unique_chunks_fetched": len(needed_shas),
        "verified": True,
    }


def repo_check(
    client: Any,
    folder_id: str,
    *,
    prune: bool = False,
    passphrase: Optional[str] = None,
) -> dict[str, Any]:
    """Audit repository referential integrity and optionally prune unreferenced chunks.

    An encrypted repository requires its passphrase: the audit reads snapshot
    metadata, which is never exposed without the key.
    """
    client.require_owner()
    end = time.monotonic() + float(getattr(client, "deadline", 1200))
    cfg, obj_folder_id, snap_folder_id, _ = _open_or_verify_repo(
        client, normalize_code(folder_id), end
    )
    _require_passphrase_for_encrypted(cfg, passphrase)
    _, snap_files = _list_folder_all(client, snap_folder_id, end)
    _, obj_files = _list_folder_all(client, obj_folder_id, end)

    referenced: set[str] = set()
    snapshot_count = 0
    for nm, meta in sorted(snap_files.items()):
        if not nm.endswith(SNAPSHOT_SUFFIX):
            continue
        snapshot_count += 1
        doc = _decode_snapshot_doc(_read_remote_bytes(client, meta, end), passphrase)
        for fentry in doc.get("files", []):
            for cref in fentry.get("chunks", []):
                referenced.add(str(cref["sha256"]))

    stored: dict[str, str] = {
        nm[: -len(CHUNK_SUFFIX)]: str(meta["id"])
        for nm, meta in obj_files.items()
        if nm.endswith(CHUNK_SUFFIX)
    }
    missing = sorted(referenced - set(stored))
    orphans = sorted(set(stored) - referenced)
    pruned = 0
    if prune and orphans:
        orphan_ids = [stored[h] for h in orphans]
        for i in range(0, len(orphan_ids), 500):
            client.delete(orphan_ids[i : i + 500])
        pruned = len(orphan_ids)

    if missing:
        raise GofileError("INTEGRITY_ERROR", f"Repository missing {len(missing)} referenced chunks")
    return {
        "ok": True,
        "snapshots_checked": snapshot_count,
        "referenced_chunks": len(referenced),
        "stored_chunks": len(stored),
        "orphan_chunks": len(orphans),
        "pruned_chunks": pruned,
    }
