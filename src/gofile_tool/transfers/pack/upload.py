"""Pack upload: shard planning, parity, and manifest publication."""

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file
from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.filesystem.source import open_source
from gofile_tool.telemetry import state_dir
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.erasure import MAX_DATA_SHARDS, MAX_PARITY_SHARDS, rs_encode
from gofile_tool.transfers.signing import SIGNATURE_FIELD, sign_manifest

from .common import MANIFEST_SUFFIX
from .compression import prepare_spool, sample_codec
from .limits import DEFAULT_CHUNK_BYTES, MAX_PACK_WORKERS, MIN_CHUNK_BYTES
from .transport import (
    _can_stream_directly,
    _merkle_root,
    _upload_bytes_zero_disk,
    _upload_raw_buffer,
    _upload_slice_zero_disk,
    _upload_spool_zero_disk,
)

RESUME_JOURNAL_PREFIX = "gft.pack-resume."
_RESUME_LOCK = threading.Lock()
_RESUME_MAX_BYTES = 1024 * 1024
_RESUME_KEEP_LINES = 2048
# Mirrors `normalize_code`: journal identifiers must already be content-code shaped
# (no paths, spaces, or punctuation) before any reuse logic touches them.
_ID_PATTERN = re.compile(r"[A-Za-z0-9-]{1,128}")


def _resume_journal_path(source_sha256: str) -> Path:
    """Return the resume-journal path keyed by the full source digest."""
    return state_dir() / f"{RESUME_JOURNAL_PREFIX}{source_sha256}.jsonl"


RESUME_LOCK_SUFFIX = ".lock"
# The critical sections are a bounded journal read and one append, so a short
# wait separates "a real concurrent run" from "a stale file left by a crash".
_RESUME_LOCK_WAIT_S = 5.0
_RESUME_LOCK_POLL_S = 0.1


def _resume_lock_path(source_sha256: str) -> Path:
    """Return the cross-process lock path keyed by the full source digest."""
    return state_dir() / f"{RESUME_JOURNAL_PREFIX}{source_sha256}{RESUME_LOCK_SUFFIX}"


def _wait_for_resume_lock(fd: int, wait: float) -> None:
    """Poll the digest lock for up to `wait` seconds, then raise `BUSY`."""
    deadline = time.monotonic() + wait
    while True:
        try:
            lock_file(fd)
            return
        except GofileError:
            if time.monotonic() >= deadline:
                raise GofileError(
                    "BUSY",
                    "Another pack-upload holds this source's resume journal; "
                    "retry later, wait for it to finish, or pass --no-resume",
                    retryable=True,
                ) from None
            time.sleep(_RESUME_LOCK_POLL_S)


@contextmanager
def _resume_lock(source_sha256: str, wait: float = _RESUME_LOCK_WAIT_S) -> Iterator[None]:
    """Serialize runs that share one source digest, or raise `BUSY`.

    A lock file left behind by a killed process carries no lock, because the
    operating system drops advisory locks with the descriptor, so a stale file
    never blocks a later run. Closing the descriptor releases the lock on every
    exit path, including exceptions. An unusable state directory disables the
    lock instead of failing the upload, matching the journal's best-effort rule.
    """
    try:
        path = _resume_lock_path(source_sha256)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield
        return
    try:
        _wait_for_resume_lock(fd, wait)
        yield
    finally:
        os.close(fd)


def _journal_append_part(source_sha256: str, chunk_size: int, record: dict[str, Any]) -> None:
    """Append one completed part to its resume journal; I/O is best-effort by design.

    The journal is local-only and append-only (created once, entries never
    updated in place), so a crash mid-write cannot invalidate earlier entries.
    Appends serialize on the per-digest cross-process lock, so a concurrent run
    can neither interleave an append with the trim rewrite nor lose a line; if
    that lock stays busy past the wait this single record is skipped rather than
    failing the upload.
    """
    line = json.dumps(
        {
            "ts": round(time.time(), 3),
            "source_sha256": source_sha256,
            "chunk_size": chunk_size,
            **record,
        },
        separators=(",", ":"),
    )
    try:
        path = _resume_journal_path(source_sha256)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _resume_lock(source_sha256), _RESUME_LOCK:
            # Owner-only state: the journal records file names, sizes and remote
            # ids, so the directory stays0700 and the file0600 — created with
            # those modes and re-tightened on every append (best-effort).
            os.chmod(path.parent, 0o700)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                os.chmod(path, 0o600)
                fh.write(line + "\n")
            if path.stat().st_size > _RESUME_MAX_BYTES:
                lines = path.read_text(encoding="utf-8").splitlines()[-_RESUME_KEEP_LINES:]
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                os.chmod(path, 0o600)
    except (OSError, GofileError):
        # A full or read-only state directory, or a journal another process holds
        # for longer than the lock wait, must not fail the upload itself.
        return


def _journal_entry_valid(entry: dict[str, Any], source_sha256: str, chunk_size: int) -> bool:
    """Shape check for one journal line (digest and chunk matching happen in the loader).

    Malformed lines and non-identifier strings are rejected: a journal entry can
    only ever narrow what gets re-uploaded, never widen trust.
    """
    if entry.get("source_sha256") != source_sha256:
        return False
    if entry.get("chunk_size") != chunk_size:
        return False
    for key in ("name", "sha256", "file_id", "pack_folder_id"):
        if not isinstance(entry.get(key), str):
            return False
    if not _ID_PATTERN.fullmatch(entry["file_id"]):
        return False
    if not _ID_PATTERN.fullmatch(entry["pack_folder_id"]):
        return False
    index = entry.get("index")
    remote_size = entry.get("remote_size")
    if type(index) is not int or type(remote_size) is not int:
        return False
    return index >= 0 and remote_size >= 0


def _read_journal_entries(path: Path) -> list[dict[str, Any]]:
    """Parse a journal file, skipping malformed lines (a torn write is normal)."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    entries: list[dict[str, Any]] = []
    for line in raw.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _load_resume_candidates(source_sha256: str, chunk_size: int) -> dict[int, dict[str, Any]]:
    """Return well-formed journal entries for this source+chunk, latest entry per part index."""
    try:
        entries = _read_journal_entries(_resume_journal_path(source_sha256))
    except OSError:  # an unavailable state dir simply means "no journal"
        return {}
    candidates: dict[int, dict[str, Any]] = {}
    for entry in entries:
        if _journal_entry_valid(entry, source_sha256, chunk_size):
            candidates[entry["index"]] = entry
    return candidates


def _resume_folder(candidates: dict[int, dict[str, Any]]) -> str:
    """Pick the pack folder holding the majority of journal candidates (non-empty input)."""
    counts: dict[str, int] = {}
    for entry in candidates.values():
        folder = entry["pack_folder_id"]  # validated by the loader
        counts[folder] = counts.get(folder, 0) + 1
    return max(counts.items(), key=lambda item: item[1])[0]


def _prepare_resume(
    client: Any, source_sha256: str, chunk_size: int
) -> tuple[dict[int, dict[str, Any]], Optional[str]]:
    """Load journal candidates and pick a live pack folder to reuse (or drop them all)."""
    if not client.token:
        client.new_account()
    candidates = _load_resume_candidates(source_sha256, chunk_size)
    if not candidates:
        return {}, None
    reuse_folder = _resume_folder(candidates)
    if not _folder_alive(client, reuse_folder):
        return {}, None
    return candidates, reuse_folder


def _folder_alive(client: Any, folder_id: str) -> bool:
    """Report whether the journaled pack folder still exists and is a folder."""
    try:
        data = client.info(folder_id).get("data")
    except GofileError:
        return False
    return isinstance(data, dict) and data.get("type") == "folder"


def _remote_part_alive(client: Any, candidate: dict[str, Any]) -> bool:
    """True when the journaled remote part still exists with the expected shape."""
    try:
        data = client.info(candidate["file_id"]).get("data")
    except GofileError:
        return False
    return bool(
        isinstance(data, dict)
        and data.get("type") == "file"
        and data.get("name") == candidate["name"]
        and data.get("size") == candidate["remote_size"]
    )


def _rebuilt_part(candidate: dict[str, Any], offset: int, length: int) -> dict[str, Any]:
    """Manifest entry for a verified (reused) part, carrying optional codec fields."""
    entry: dict[str, Any] = {
        "index": candidate["index"],
        "name": candidate["name"],
        "offset": offset,
        "size": length,
        "sha256": candidate["sha256"],
        "md5": candidate.get("md5"),
        "file_id": candidate["file_id"],
    }
    codec = candidate.get("codec")
    if codec in ("deflate", "zstd"):
        entry["codec"] = codec
    wire_size = candidate.get("wire_size")
    if isinstance(wire_size, int) and not isinstance(wire_size, bool) and wire_size >= 0:
        entry["wire_size"] = wire_size
    shard_code = candidate.get("shard_code")
    if isinstance(shard_code, str) and shard_code:
        entry["shard_code"] = shard_code
    return entry


def _verify_resume_candidate(
    client: Any, candidate: dict[str, Any], src: Path, offset: int, length: int
) -> Optional[dict[str, Any]]:
    """Re-check a journal entry against the local source and the remote file; `None` = distrust.

    Trust needs both digests: the recorded plaintext SHA-256 must match the
    freshly computed part digest (a changed source invalidates the journal) and
    `info` must still show the same file name and wire size (existence + size).
    """
    if int(candidate.get("size", -1)) != length:
        return None
    hasher = hashlib.sha256()
    with open_source(src) as fh:
        fh.seek(offset)
        remaining = length
        while remaining > 0:
            chunk = fh.read(min(1 << 20, remaining))
            if not chunk:
                return None
            hasher.update(chunk)
            remaining -= len(chunk)
    if hasher.hexdigest() != candidate["sha256"]:
        return None
    if not _remote_part_alive(client, candidate):
        return None
    return _rebuilt_part(candidate, offset, length)


def _prepare_shard_targets(
    primary_client: Any,
    shard_clients: Optional[Sequence[Any]],
    base_name: str,
    primary_folder_id: str,
) -> list[tuple[Any, str, Optional[str]]]:
    """Return `[(client, folder_id, share_code), ...]` across primary + auxiliary shard clients."""
    if not shard_clients:
        return [(primary_client, primary_folder_id, None)]
    targets: list[tuple[Any, str, Optional[str]]] = []
    for aux in shard_clients:
        if not aux.token:
            aux.new_account()
        acc = aux.manage("account")
        root_id = normalize_code(acc["data"]["rootFolder"])
        sub = aux.manage("mkdir", root_id, value=f"{base_name}.gftshard")
        fid = normalize_code(sub["data"]["id"])
        aux.set_public(fid)
        info = aux.info(fid)["data"]
        code_val = info.get("code")
        code_str = code_val if isinstance(code_val, str) and code_val else fid
        targets.append((aux, fid, code_str))
    return targets


def pack_extra_bytes(total_size: int, chunk_size: int, parity_shards: int) -> int:
    """Bytes `pack-upload` sends beyond the source file (padded parity shards).

    Mirrors `_plan_pack_parts` (including the chunk-size raise for packs with
    too many data shards) so byte-cap preflights budget what is actually sent:
    every parity shard is padded up to `shard_unit == chunk_size`.
    """
    if parity_shards <= 0 or total_size <= 0:
        return 0
    count = (total_size + chunk_size - 1) // chunk_size
    if count > MAX_DATA_SHARDS:
        needed = -(-total_size // MAX_DATA_SHARDS)
        chunk_size = -(-needed // MIN_CHUNK_BYTES) * MIN_CHUNK_BYTES
    return parity_shards * chunk_size


def _validate_pack_upload(
    chunk_size: Any, workers: Any, parity_shards: Any, source_path: Union[str, os.PathLike[str]]
) -> Path:
    """Validate pack bounds and return the resolved source file."""
    if (
        not isinstance(chunk_size, int)
        or isinstance(chunk_size, bool)
        or chunk_size < MIN_CHUNK_BYTES
    ):
        raise GofileError("INVALID_INPUT", "chunk_size must be at least 1 MiB")
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_PACK_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_PACK_WORKERS}")
    if type(parity_shards) is not int or not 0 <= parity_shards <= MAX_PARITY_SHARDS:
        raise GofileError("INVALID_INPUT", f"parity_shards must be 0..{MAX_PARITY_SHARDS}")
    src = Path(source_path).resolve()
    if not src.is_file() or src.is_symlink():
        raise GofileError("INVALID_INPUT", "Pack upload source must be a regular file")
    return src


def _ensure_pack_parent(
    client: Any,
    folder_id: Optional[str],
    base_name: str,
    reuse_folder_id: Optional[str] = None,
) -> tuple[str, str]:
    """Resolve the parent folder (account root when needed) and create the pack folder.

    `reuse_folder_id` skips creation and returns the existing pack folder a
    resume journal points at, so re-uploaded parts and the manifest stay together.
    """
    if not client.token:
        client.new_account()
    parent_folder = normalize_code(folder_id) if folder_id else None
    if reuse_folder_id is not None:
        return parent_folder or "", normalize_code(reuse_folder_id)
    if not parent_folder:
        acc = client.manage("account")
        parent_folder = normalize_code(acc["data"]["rootFolder"])
    pack_folder_resp = client.manage("mkdir", parent_folder, value=f"{base_name}.gftpack")
    return parent_folder, normalize_code(pack_folder_resp["data"]["id"])


def _plan_pack_parts(
    src: Path,
    total_size: int,
    chunk_size: int,
    parity_shards: int,
    single_pass: bool,
) -> tuple[list[tuple[int, int, int]], int, Optional[str], list[str]]:
    """Compute the full-file digest and the part specs, raising chunk size for parity limits.

    Reed-Solomon parity needs at most MAX_DATA_SHARDS data shards: the chunk size is raised
    to the smallest whole MiB that keeps the pack within the limit instead of refusing the
    upload; every part records its own offset and size.
    """
    warnings: list[str] = []
    full_sha256: Optional[str] = None
    if not single_pass:
        full_sha = hashlib.sha256()
        with open_source(src) as fh:
            for buf in iter(lambda: fh.read(1 << 20), b""):
                full_sha.update(buf)
        full_sha256 = full_sha.hexdigest()

    if total_size == 0:
        part_specs = [(0, 0, 0)]
    else:
        count = (total_size + chunk_size - 1) // chunk_size
        if parity_shards > 0 and count > MAX_DATA_SHARDS:
            needed = -(-total_size // MAX_DATA_SHARDS)
            chunk_size = -(-needed // MIN_CHUNK_BYTES) * MIN_CHUNK_BYTES
            count = (total_size + chunk_size - 1) // chunk_size
            warnings.append(
                f"chunk_size raised to {chunk_size} bytes so the parity pack keeps at most "
                f"{MAX_DATA_SHARDS} data shards"
            )
        part_specs = [
            (idx, idx * chunk_size, min(chunk_size, total_size - idx * chunk_size))
            for idx in range(count)
        ]
    return part_specs, chunk_size, full_sha256, warnings


def _build_parity_entries(
    src: Path,
    part_specs: list[tuple[int, int, int]],
    shard_unit: int,
    parity_shards: int,
    base_name: str,
    shard_targets: list[Any],
    end: float,
) -> list[dict[str, Any]]:
    """Encode Reed-Solomon parity shards and upload them to their target folders."""
    parity_entries: list[dict[str, Any]] = []
    if parity_shards <= 0 or shard_unit <= 0:
        return parity_entries
    padded_blocks: list[bytes] = []
    with open_source(src) as pfh:
        for _, offset, length in part_specs:
            pfh.seek(offset)
            raw = pfh.read(length)
            if len(raw) < shard_unit:
                raw = raw + bytes(shard_unit - len(raw))
            padded_blocks.append(raw)
    parity_blocks = rs_encode(padded_blocks, parity_shards)
    for p_idx, p_bytes in enumerate(parity_blocks):
        pname = f"{base_name}.parity.{p_idx:06d}"
        p_client, p_folder, p_code = shard_targets[(len(part_specs) + p_idx) % len(shard_targets)]
        pres = _upload_raw_buffer(
            p_client, p_bytes, pname, p_folder, end, _can_stream_directly(p_client)
        )
        p_entry: dict[str, Any] = {
            "index": p_idx,
            "name": pname,
            "size": len(p_bytes),
            "sha256": pres["sha256"],
            "md5": pres["md5"],
            "file_id": pres["file_id"],
        }
        if p_code is not None:
            p_entry["shard_code"] = p_code
        parity_entries.append(p_entry)
    return parity_entries


def _pack_manifest(
    parity_shards: int,
    single_pass: bool,
    sign_private_key: Optional[str],
    shard_clients: Optional[Sequence[Any]],
    base_name: str,
    total_size: int,
    full_sha256: Optional[str],
    merkle_hex: str,
    chunk_size: int,
    ordered_parts: list[dict[str, Any]],
    shard_unit: int,
    parity_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble the pack manifest document (unsigned)."""
    use_v2 = bool(parity_shards > 0 or single_pass or sign_private_key or shard_clients)
    manifest: dict[str, Any] = {
        "pack_version": 2 if use_v2 else 1,
        "original_name": base_name,
        "total_size": total_size,
        "sha256": full_sha256,
        "merkle_sha256": merkle_hex,
        "chunk_size": chunk_size,
        "part_count": len(ordered_parts),
        "parts": ordered_parts,
    }
    if parity_shards > 0:
        manifest["parity_shards"] = parity_shards
        manifest["shard_unit"] = shard_unit
        manifest["parity"] = parity_entries
    return manifest


def _drop_previous_manifest(client: Any, pack_folder_id: str, end: float) -> None:
    """Best-effort removal of a reused folder's previous manifest files."""
    try:
        for item in client.walk(pack_folder_id, _end=end):
            if str(item.get("name") or "").endswith(MANIFEST_SUFFIX):
                try:
                    client.delete(item["id"])
                except GofileError:
                    pass
    except GofileError:
        pass


def _upload_pack_manifest(
    client: Any, manifest: dict[str, Any], base_name: str, pack_folder_id: str, end: float
) -> dict[str, Any]:
    """Serialize and upload the manifest to the pack folder, returning its upload record."""
    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
    manifest_filename = base_name + MANIFEST_SUFFIX
    if _can_stream_directly(client):
        return _upload_bytes_zero_disk(
            client, manifest_bytes, manifest_filename, pack_folder_id, end
        )
    with tempfile.TemporaryDirectory(prefix="gft-pack-manifest-") as mdir:
        mpath = Path(mdir) / manifest_filename
        mpath.write_bytes(manifest_bytes)
        res: dict[str, Any] = client.upload(mpath, folder_id=pack_folder_id, public=False)
        return res


def pack_upload(
    client: Any,
    source_path: Union[str, os.PathLike[str]],
    *,
    folder_id: Optional[str] = None,
    chunk_size: int = DEFAULT_CHUNK_BYTES,
    workers: int = 4,
    public: bool = False,
    parity_shards: int = 0,
    single_pass: bool = False,
    sign_private_key: Optional[str] = None,
    shard_clients: Optional[Sequence[Any]] = None,
    compression: str = "auto",
    resume: bool = True,
    progress_callback: Optional[Callable[[int, Optional[int]], None]] = None,
) -> dict[str, Any]:
    """Split `source_path` into verified parts (+ optional RS parity & signature) and upload."""
    if compression not in ("auto", "off"):
        raise GofileError("INVALID_INPUT", "compression must be 'auto' or 'off'")
    src = _validate_pack_upload(chunk_size, workers, parity_shards, source_path)
    base_name = component(src.name)

    with open_source(src) as stat_fh:
        total_size = os.fstat(stat_fh.fileno()).st_size

    part_specs, chunk_size, full_sha256, warnings = _plan_pack_parts(
        src, total_size, chunk_size, parity_shards, single_pass
    )

    # Resume: only keyed packs (full digest) can resume; candidates are re-checked
    # per part inside the workers, so a stale journal only costs one digest pass.
    candidates: dict[int, dict[str, Any]] = {}
    reuse_folder: Optional[str] = None
    if resume and full_sha256 is not None:
        with _resume_lock(full_sha256):
            candidates, reuse_folder = _prepare_resume(client, full_sha256, chunk_size)

    parent_folder, pack_folder_id = _ensure_pack_parent(
        client, folder_id, base_name, reuse_folder_id=reuse_folder
    )

    shard_targets = _prepare_shard_targets(client, shard_clients, base_name, pack_folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 3600))
    parts_meta: dict[int, dict[str, Any]] = {}
    wire_sizes: dict[int, int] = {}
    errors: list[BaseException] = []
    lock = threading.Lock()
    done_bytes = 0
    resumed_count = 0

    def upload_part(spec: tuple[int, int, int]) -> None:
        """Upload one pack part to its shard target and record its digest."""
        nonlocal done_bytes, resumed_count
        if errors:
            return
        idx, offset, length = spec
        part_name = f"{base_name}.part.{idx:06d}"
        s_client, s_folder, s_code = shard_targets[idx % len(shard_targets)]
        direct = _can_stream_directly(s_client)
        candidate = candidates.get(idx)
        if candidate is not None:
            reused = _verify_resume_candidate(client, candidate, src, offset, length)
            if reused is not None:
                with lock:
                    parts_meta[idx] = reused
                    wire_sizes[idx] = int(reused.get("wire_size", length))
                    done_bytes += length
                    resumed_count += 1
                    current_done = done_bytes
                if progress_callback is not None:
                    progress_callback(current_done, total_size)
                return
            # The journaled remote part is stale or gone: drop it best-effort so
            # the re-upload below does not leave a same-name duplicate behind.
            try:
                client.delete(candidate["file_id"])
            except GofileError:
                pass
        try:
            # Adaptive wire compression: the bounded sample picks a codec, the
            # full spool re-checks the ratio, and incompressible parts stay raw.
            codec: Optional[str] = None
            if compression != "off" and length > 0:
                codec = sample_codec(src, offset, length)
            res: Optional[dict[str, Any]] = None
            if codec is not None:
                with tempfile.TemporaryDirectory(prefix="gft-pack-zip-") as zdir:
                    spool = Path(zdir) / part_name
                    prepared = prepare_spool(src, offset, length, codec, spool)
                    if prepared is None:
                        codec = None  # the full ratio missed the promise; go raw
                    else:
                        plain_sha_hex, wire_md5, wire_len = prepared
                        if direct:
                            res = gated(
                                controller,
                                _upload_spool_zero_disk,
                                s_client,
                                spool,
                                part_name,
                                wire_md5,
                                wire_len,
                                plain_sha_hex,
                                s_folder,
                                end,
                            )
                        else:
                            ures = gated(
                                controller,
                                s_client.upload,
                                spool,
                                folder_id=s_folder,
                                public=False,
                            )
                            remote_md5 = ures.get("md5")
                            if (
                                isinstance(remote_md5, str)
                                and remote_md5
                                and remote_md5.lower() != wire_md5
                            ):
                                raise GofileError(
                                    "INTEGRITY_ERROR", "Uploaded pack part MD5 mismatch"
                                )
                            res = {
                                "file_id": ures["file_id"],
                                "md5": remote_md5 or wire_md5,
                                "sha256": plain_sha_hex,
                            }
                        res["codec"] = codec
                        res["wire_size"] = wire_len
            if res is None:
                if direct:
                    res = gated(
                        controller,
                        _upload_slice_zero_disk,
                        s_client,
                        src,
                        part_name,
                        offset,
                        length,
                        s_folder,
                        end,
                    )
                else:
                    with tempfile.TemporaryDirectory(prefix="gft-pack-") as tmpdir:
                        part_file = Path(tmpdir) / part_name
                        part_sha = hashlib.sha256()
                        with open_source(src) as rfh, open(part_file, "wb") as wfh:
                            rfh.seek(offset)
                            rem = length
                            while rem > 0:
                                chunk = rfh.read(min(1 << 20, rem))
                                if not chunk:
                                    raise GofileError(
                                        "INTEGRITY_ERROR", "Source truncated during pack upload"
                                    )
                                part_sha.update(chunk)
                                wfh.write(chunk)
                                rem -= len(chunk)
                        ures = gated(
                            controller,
                            s_client.upload,
                            part_file,
                            folder_id=s_folder,
                            public=False,
                        )
                        res = {
                            "file_id": ures["file_id"],
                            "md5": ures.get("md5"),
                            "sha256": part_sha.hexdigest(),
                        }
            part_sha_hex = res["sha256"]
            entry: dict[str, Any] = {
                "index": idx,
                "name": part_name,
                "offset": offset,
                "size": length,
                "sha256": part_sha_hex,
                "md5": res.get("md5"),
                "file_id": res["file_id"],
            }
            if res.get("codec"):
                entry["codec"] = res["codec"]
            if res.get("wire_size") is not None:
                # Persisted so `pack-inspect` can report real wire savings later.
                entry["wire_size"] = res["wire_size"]
            if s_code is not None:
                entry["shard_code"] = s_code
            with lock:
                parts_meta[idx] = entry
                wire_sizes[idx] = int(res.get("wire_size", length))
                done_bytes += length
                current_done = done_bytes
            if full_sha256 is not None:
                record = dict(entry)
                record["pack_folder_id"] = pack_folder_id
                record["remote_size"] = int(res.get("wire_size", length))
                _journal_append_part(full_sha256, chunk_size, record)
            if progress_callback is not None:
                progress_callback(current_done, total_size)
        except BaseException as exc:
            with lock:
                if not errors:
                    errors.append(exc)

    controller = transfer_window(client, min(workers, len(part_specs)), fresh=True)
    with ThreadPoolExecutor(max_workers=min(workers, len(part_specs))) as pool:
        list(pool.map(upload_part, part_specs))
    if errors:
        raise errors[0]

    ordered_parts = [parts_meta[i] for i in range(len(part_specs))]
    merkle_hex = _merkle_root([p["sha256"] for p in ordered_parts])

    shard_unit = chunk_size if total_size > 0 else 0
    parity_entries = _build_parity_entries(
        src, part_specs, shard_unit, parity_shards, base_name, shard_targets, end
    )

    manifest = _pack_manifest(
        parity_shards,
        single_pass,
        sign_private_key,
        shard_clients,
        base_name,
        total_size,
        full_sha256,
        merkle_hex,
        chunk_size,
        ordered_parts,
        shard_unit,
        parity_entries,
    )
    if sign_private_key:
        manifest = sign_manifest(manifest, sign_private_key)

    if reuse_folder is not None:
        # A reused folder already holds this pack's previous manifest: drop it
        # (best-effort) so the new manifest does not create a same-name duplicate.
        _drop_previous_manifest(client, pack_folder_id, end)

    mres = _upload_pack_manifest(client, manifest, base_name, pack_folder_id, end)

    share_link: Optional[str] = mres.get("link") or mres.get("page")
    if public:
        client.set_public(pack_folder_id)
    folder_info = client.info(pack_folder_id)["data"]
    if isinstance(folder_info.get("code"), str) and folder_info["code"]:
        share_link = "https://gofile.io/d/" + folder_info["code"]

    client_warnings = getattr(client, "warnings", None)
    if isinstance(client_warnings, list):
        client_warnings.extend(warnings)
    return {
        "ok": True,
        "pack_version": manifest["pack_version"],
        "pack_folder_id": pack_folder_id,
        "chunk_size": chunk_size,
        "warnings": warnings,
        "code": folder_info.get("code"),
        "link": share_link,
        "original_name": base_name,
        "total_size": total_size,
        "sha256": full_sha256 or merkle_hex,
        "merkle_sha256": merkle_hex,
        "part_count": len(ordered_parts),
        "parity_shards": parity_shards,
        "resumed_parts": resumed_count,
        "signed": SIGNATURE_FIELD in manifest,
        "manifest_file_id": mres["file_id"],
        "compression": {
            "enabled": compression,
            "parts_compressed": sum(1 for p in ordered_parts if p.get("codec")),
            "parts_total": len(ordered_parts),
            "wire_bytes": sum(wire_sizes[i] for i in range(len(ordered_parts))),
            "plain_bytes": sum(p["size"] for p in ordered_parts),
        },
    }
