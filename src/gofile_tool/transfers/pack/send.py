"""Pack upload: shard planning, parity, and manifest publication."""

import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.filesystem.source import open_source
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


def _ensure_pack_parent(client: Any, folder_id: Optional[str], base_name: str) -> tuple[str, str]:
    """Resolve the parent folder (account root when needed) and create the pack folder."""
    if not client.token:
        client.new_account()
    parent_folder = normalize_code(folder_id) if folder_id else None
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
    progress_callback: Optional[Callable[[int, Optional[int]], None]] = None,
) -> dict[str, Any]:
    """Split `source_path` into verified parts (+ optional RS parity & signature) and upload."""
    if compression not in ("auto", "off"):
        raise GofileError("INVALID_INPUT", "compression must be 'auto' or 'off'")
    src = _validate_pack_upload(chunk_size, workers, parity_shards, source_path)
    base_name = component(src.name)

    parent_folder, pack_folder_id = _ensure_pack_parent(client, folder_id, base_name)

    with open_source(src) as stat_fh:
        total_size = os.fstat(stat_fh.fileno()).st_size

    part_specs, chunk_size, full_sha256, warnings = _plan_pack_parts(
        src, total_size, chunk_size, parity_shards, single_pass
    )

    shard_targets = _prepare_shard_targets(client, shard_clients, base_name, pack_folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 3600))
    parts_meta: dict[int, dict[str, Any]] = {}
    wire_sizes: dict[int, int] = {}
    errors: list[BaseException] = []
    lock = threading.Lock()
    done_bytes = 0

    def upload_part(spec: tuple[int, int, int]) -> None:
        """Upload one pack part to its shard target and record its digest."""
        nonlocal done_bytes
        if errors:
            return
        idx, offset, length = spec
        part_name = f"{base_name}.part.{idx:06d}"
        s_client, s_folder, s_code = shard_targets[idx % len(shard_targets)]
        direct = _can_stream_directly(s_client)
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
