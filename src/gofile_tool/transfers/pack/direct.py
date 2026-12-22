"""Pack download: zero-staging parallel `pwrite` reconstruction."""

import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, trusted_download_url
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.erasure import rs_reconstruct
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error
from gofile_tool.transfers.signing import verify_manifest

from .common import MANIFEST_SUFFIX
from .compression import PartDecoder
from .inspect import _fetch_remote_bytes, _index_remote_pack_files
from .manifest import _load_manifest
from .transport import _merkle_root


def _recover_failed_parts(
    rw_fd: int,
    client: Any,
    end: float,
    parts_list: list[dict[str, Any]],
    parity_list: list[dict[str, Any]],
    failed_indices: list[int],
    parity_count: int,
    shard_unit: int,
    pwrite_fn: Callable[..., int],
    pread_fn: Callable[..., bytes],
    resolve_remote: Callable[[dict[str, Any]], Optional[dict[str, Any]]],
    transport_errors: list[GofileError],
) -> int:
    """Reconstruct failed pack parts from parity; return the recovered shard count."""
    recovered_shards = 0
    if failed_indices:
        if parity_count == 0 or len(failed_indices) > parity_count or shard_unit <= 0:
            if transport_errors:
                # A part that the store never served is a transport failure, not
                # evidence that the pack is corrupt.
                raise transport_errors[0]
            raise GofileError(
                "INTEGRITY_ERROR",
                f"Missing or corrupt pack parts ({len(failed_indices)}) exceed parity ({parity_count})",
            )
        k = len(parts_list)
        stripe: list[Optional[bytes]] = [None] * (k + parity_count)
        failed_set = set(failed_indices)
        for i, part in enumerate(parts_list):
            if i not in failed_set:
                raw = pread_fn(rw_fd, int(part["size"]), int(part["offset"]))
                if len(raw) < shard_unit:
                    raw = raw + bytes(shard_unit - len(raw))
                stripe[i] = raw
        for p_entry in parity_list:
            p_idx = int(p_entry["index"])
            p_rmeta = resolve_remote(p_entry)
            if p_rmeta is None:
                continue
            try:
                p_raw = _fetch_remote_bytes(client, p_rmeta, end)
            except (GofileError, requests.RequestException):
                continue
            if len(p_raw) == shard_unit and hashlib.sha256(p_raw).hexdigest() == p_entry["sha256"]:
                stripe[k + p_idx] = p_raw

        healed = rs_reconstruct(stripe, k, parity_count)
        for idx in sorted(failed_set):
            part = parts_list[idx]
            actual = healed[idx][: int(part["size"])]
            if hashlib.sha256(actual).hexdigest() != part["sha256"]:
                raise GofileError(
                    "INTEGRITY_ERROR", f"Reed-Solomon healed shard failed SHA-256: {idx}"
                )
            pwrite_fn(rw_fd, actual, int(part["offset"]))
            recovered_shards += 1

    return recovered_shards


def _index_shard_folders(
    client: Any,
    parts_list: list[dict[str, Any]],
    parity_list: list[dict[str, Any]],
    end: float,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Index every referenced shard folder exactly once, on demand."""
    shard_folders: dict[str, dict[str, dict[str, Any]]] = {}
    for entry in [*parts_list, *parity_list]:
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode and scode not in shard_folders:
            shard_folders[scode] = _index_remote_pack_files(client, scode, None, end)
    return shard_folders


def _verify_reassembled_store(
    store: SafeStore, manifest: dict[str, Any], parts_list: list[dict[str, Any]]
) -> str:
    """Verify the reassembled `.part` against full-file SHA-256 and Merkle root."""
    expected_full_sha = manifest.get("sha256")
    computed_sha = hashlib.sha256()
    with store.open(".part") as vfh:
        for chunk in iter(lambda: vfh.read(1 << 20), b""):
            computed_sha.update(chunk)
    full_hex = computed_sha.hexdigest()
    if isinstance(expected_full_sha, str) and expected_full_sha and full_hex != expected_full_sha:
        store.remove(".part")
        raise GofileError("INTEGRITY_ERROR", "Reassembled file failed SHA-256 verification")
    expected_merkle = manifest.get("merkle_sha256")
    if isinstance(expected_merkle, str) and expected_merkle:
        if _merkle_root([p["sha256"] for p in parts_list]) != expected_merkle:
            store.remove(".part")
            raise GofileError("INTEGRITY_ERROR", "Manifest Merkle root mismatch")
    store.commit()
    return full_hex


def _direct_pwrite_unpack(
    client: Any,
    code: str,
    out_root: Path,
    *,
    workers: int,
    password: Optional[str],
    verify_pubkey: Optional[str],
    progress_callback: Optional[Callable[[int, Optional[int]], None]],
) -> dict[str, Any]:
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 3600))
    by_name = _index_remote_pack_files(client, code, password, end)
    manifest_items = [v for k, v in by_name.items() if k.endswith(MANIFEST_SUFFIX)]
    if len(manifest_items) != 1:
        raise GofileError("SCHEMA_ERROR", "Expected exactly one .gftpack.json manifest")
    manifest = _load_manifest(_fetch_remote_bytes(client, manifest_items[0], end))
    if verify_pubkey:
        verify_manifest(manifest, verify_pubkey)

    orig_name = component(manifest["original_name"])
    final_path = out_root / orig_name
    if final_path.exists():
        raise GofileError("COLLISION", f"Destination already exists: {final_path}")

    total_size = int(manifest["total_size"])
    parts_list: list[dict[str, Any]] = manifest["parts"]
    parity_count = int(manifest.get("parity_shards") or 0)
    shard_unit = int(manifest.get("shard_unit") or manifest.get("chunk_size") or 0)
    parity_list: list[dict[str, Any]] = manifest.get("parity") or []

    shard_folders = _index_shard_folders(client, parts_list, parity_list, end)

    def resolve_remote(entry: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Return the remote record of a manifest entry from its shard or main folder."""
        nm = component(entry["name"])
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode:
            return shard_folders.get(scode, {}).get(nm)
        return by_name.get(nm)

    pwrite_fn = os.pwrite
    pread_fn = os.pread

    with SafeStore(out_root, {"name": orig_name}) as store:
        rw_fd = store.open_rw_fd(".part")
        try:
            os.ftruncate(rw_fd, total_size)
            lock = threading.Lock()
            failed_indices: list[int] = []
            transport_errors: list[GofileError] = []
            fatal_errors: list[BaseException] = []
            done_bytes = 0

            def stream_part(idx_and_part: tuple[int, dict[str, Any]]) -> None:
                """Download one part into its offset and record a missing part or failure."""
                nonlocal done_bytes
                idx, part = idx_and_part
                if fatal_errors:
                    return
                rmeta = resolve_remote(part)
                expected_size = int(part["size"])
                offset = int(part["offset"])
                if rmeta is None:
                    with lock:
                        failed_indices.append(idx)
                    return
                try:
                    url = trusted_download_url(rmeta.get("link"))
                    headers = {
                        "Cookie": f"accountToken={client.token}",
                        "Accept-Encoding": "identity",
                    }

                    def fetch(state: FetchState) -> int:
                        """Fetch one part, decode the wire codec, hash it, and write it."""
                        part_sha = hashlib.sha256()
                        written = 0
                        codec = part.get("codec")
                        decoder = PartDecoder(str(codec)) if codec else None
                        with client.session() as s:
                            with s.get(
                                url,
                                headers=headers,
                                stream=True,
                                timeout=client.remaining(end),
                                allow_redirects=True,
                            ) as r:
                                state.retry_after = r.headers.get("Retry-After")
                                if r.status_code != 200:
                                    raise transient_status_error(r.status_code, "Pack part fetch")
                                for chunk in r.iter_content(client.limiter.read_size()):
                                    client.remaining(end)
                                    if chunk:
                                        # The limiter paces real wire bytes; the
                                        # store and digests see plaintext.
                                        client.limiter.consume(
                                            len(chunk), end, getattr(client, "cancel_event", None)
                                        )
                                        out = decoder.feed(chunk) if decoder else chunk
                                        if out:
                                            if written + len(out) > expected_size:
                                                raise GofileError(
                                                    "INTEGRITY_ERROR", "Part exceeded size"
                                                )
                                            pwrite_fn(rw_fd, out, offset + written)
                                            part_sha.update(out)
                                            written += len(out)
                        if decoder is not None:
                            decoder.finish()
                        if written != expected_size or part_sha.hexdigest() != part["sha256"]:
                            raise GofileError(
                                "INTEGRITY_ERROR", f"Corrupt pack part: {part['name']}"
                            )
                        return written

                    written = gated(
                        controller, fetch_with_retries, client, end, fetch, "Pack part fetch"
                    )
                    with lock:
                        done_bytes += written
                        cur_done = done_bytes
                    if progress_callback is not None:
                        progress_callback(cur_done, total_size)
                except GofileError as error:
                    with lock:
                        failed_indices.append(idx)
                        if error.code != "INTEGRITY_ERROR":
                            # Only a corrupt part is an integrity failure; a part the
                            # store never served (transport, access, missing, deadline)
                            # keeps its own code.
                            transport_errors.append(error)
                except BaseException as exc:
                    with lock:
                        fatal_errors.append(exc)

            controller = transfer_window(client, min(workers, max(1, len(parts_list))), fresh=True)
            with ThreadPoolExecutor(max_workers=min(workers, max(1, len(parts_list)))) as pool:
                list(pool.map(stream_part, list(enumerate(parts_list))))
            if fatal_errors:
                raise fatal_errors[0]

            recovered_shards = _recover_failed_parts(
                rw_fd,
                client,
                end,
                parts_list,
                parity_list,
                failed_indices,
                parity_count,
                shard_unit,
                pwrite_fn,
                pread_fn,
                resolve_remote,
                transport_errors,
            )

            os.fsync(rw_fd)
        except BaseException:
            store.remove(".part")
            raise
        finally:
            os.close(rw_fd)

        full_hex = _verify_reassembled_store(store, manifest, parts_list)

    result: dict[str, Any] = {
        "ok": True,
        "file": orig_name,
        "path": str(final_path),
        "size": total_size,
        "sha256": full_hex,
        "part_count": len(parts_list),
        "recovered_shards": recovered_shards,
        "zero_temp_disk": True,
        "verified": True,
    }
    if transport_errors:
        result["warnings"] = [
            f"{len(transport_errors)} pack part(s) were unavailable after retries "
            "and were healed from parity"
        ]
    return result
