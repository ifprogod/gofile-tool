"""Pack download: staged parts, direct pwrite unpack, and reassembly."""

import hashlib
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component
from gofile_tool.filesystem.source import open_source
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.erasure import rs_reconstruct
from gofile_tool.transfers.signing import verify_manifest

from .common import MANIFEST_SUFFIX
from .compression import PartDecoder, compress_bytes, decode_bytes
from .direct import _direct_pwrite_unpack
from .inspect import _can_direct_unpack
from .manifest import _load_manifest


def _staged_part_matches(path: Path, part: Mapping[str, Any]) -> bool:
    """Return True when the staged file decodes to the size and SHA-256 the manifest records."""
    codec = part.get("codec")
    if not codec:
        if path.stat().st_size != int(part["size"]):
            return False
        digest = hashlib.sha256()
        with open_source(path) as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest() == str(part["sha256"])
    # A compressed part stages as wire bytes; only the decoded plaintext may
    # match the manifest. Any codec defect classifies the part as corrupt so
    # parity healing can rebuild it.
    try:
        digest = hashlib.sha256()
        written = 0
        decoder = PartDecoder(str(codec))
        with open_source(path) as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                out = decoder.feed(chunk)
                digest.update(out)
                written += len(out)
        decoder.finish()
    except GofileError:
        return False
    return written == int(part["size"]) and digest.hexdigest() == str(part["sha256"])


def _classify_staged_parts(
    staging: Path, parts_list: list[dict[str, Any]], parity_count: int
) -> tuple[list[Optional[Path]], list[tuple[int, Path]], list[int]]:
    """Locate every staged part; without parity a defect raises, else it is queued."""
    staged: list[Optional[Path]] = []
    intact: list[tuple[int, Path]] = []
    failed_indices: list[int] = []
    for idx, part in enumerate(parts_list):
        pname = component(part["name"])
        matches = list(staging.rglob(pname))
        path = matches[0] if len(matches) == 1 else None
        if path is not None and not _staged_part_matches(path, part):
            if parity_count == 0:
                raise GofileError("INTEGRITY_ERROR", f"Corrupt pack part: {pname}")
            path = None
        if path is None:
            if parity_count == 0:
                raise GofileError("INTEGRITY_ERROR", f"Missing pack part: {pname}")
            failed_indices.append(idx)
        else:
            intact.append((idx, path))
        staged.append(path)
    return staged, intact, failed_indices


def _heal_pack_parts(
    staging: Path,
    manifest: Mapping[str, Any],
    staged: list[Optional[Path]],
    intact: list[tuple[int, Path]],
    failed_indices: list[int],
    parity_count: int,
) -> int:
    """Reed-Solomon-reconstruct failed parts from intact data and parity shards."""
    parts_list: list[dict[str, Any]] = manifest["parts"]
    shard_unit = int(manifest.get("shard_unit") or manifest.get("chunk_size") or 0)
    parity_list: list[dict[str, Any]] = manifest.get("parity") or []
    if len(failed_indices) > parity_count:
        raise GofileError(
            "INTEGRITY_ERROR",
            f"Missing or corrupt pack parts ({len(failed_indices)}) exceed parity ({parity_count})",
        )
    k = len(parts_list)
    stripe: list[Optional[bytes]] = [None] * (k + parity_count)
    for idx, path in intact:
        part = parts_list[idx]
        raw = path.read_bytes()
        codec = part.get("codec")
        if codec:
            # Reed-Solomon operates on plaintext; staged bytes are wire format.
            raw = decode_bytes(raw, str(codec))
        if len(raw) < shard_unit:
            raw = raw + bytes(shard_unit - len(raw))
        stripe[idx] = raw
    for p_entry in parity_list:
        matches = list(staging.rglob(component(p_entry["name"])))
        if len(matches) != 1:
            continue
        p_raw = matches[0].read_bytes()
        if len(p_raw) == shard_unit and hashlib.sha256(p_raw).hexdigest() == p_entry["sha256"]:
            stripe[k + int(p_entry["index"])] = p_raw
    healed = rs_reconstruct(stripe, k, parity_count)
    for idx in sorted(failed_indices):
        part = parts_list[idx]
        actual = healed[idx][: int(part["size"])]
        if hashlib.sha256(actual).hexdigest() != part["sha256"]:
            raise GofileError("INTEGRITY_ERROR", f"Reed-Solomon healed shard failed SHA-256: {idx}")
        target = staging / component(part["name"])
        codec = part.get("codec")
        # Keep the staging area uniform: every part sits in wire format, so the
        # assembly pass decodes each one the same way.
        target.write_bytes(compress_bytes(actual, str(codec)) if codec else actual)
        staged[idx] = target
    return len(failed_indices)


def _stage_pack_parts(staging: Path, manifest: Mapping[str, Any]) -> tuple[list[Path], int]:
    """Return the staged file of every data part, healing missing or corrupt ones from parity.

    Without parity the errors are `Missing pack part` / `Corrupt pack part`; with parity the pack is
    rebuilt as in the direct-unpack path, so a client without `os.pwrite` (for example on Windows)
    can still recover a damaged pack.
    """
    parts_list: list[dict[str, Any]] = manifest["parts"]
    parity_count = int(manifest.get("parity_shards") or 0)
    staged, intact, failed_indices = _classify_staged_parts(staging, parts_list, parity_count)
    if not failed_indices:
        return [p for p in staged if p is not None], 0
    healed_count = _heal_pack_parts(staging, manifest, staged, intact, failed_indices, parity_count)
    return [p for p in staged if p is not None], healed_count


def _assemble_staged_parts(
    store: SafeStore,
    part_paths: list[Path],
    parts_list: list[dict[str, Any]],
    total_size: int,
    progress_callback: Optional[Callable[[int, Optional[int]], None]],
) -> tuple[str, int]:
    """Stream every staged part (decoding wire codecs) into the store.

    Returns the plaintext SHA-256 and the number of bytes written.
    """
    full_sha = hashlib.sha256()
    written_total = 0
    with store.open(".part", "wb") as out_fh:
        for part_path, part in zip(part_paths, parts_list):
            codec = part.get("codec")
            with open_source(part_path) as pfh:
                if codec:
                    decoder = PartDecoder(str(codec))
                    for chunk in iter(lambda: pfh.read(1 << 20), b""):
                        out = decoder.feed(chunk)
                        full_sha.update(out)
                        out_fh.write(out)
                        written_total += len(out)
                    decoder.finish()
                else:
                    for chunk in iter(lambda: pfh.read(1 << 20), b""):
                        full_sha.update(chunk)
                        out_fh.write(chunk)
                        written_total += len(chunk)
            if progress_callback is not None:
                progress_callback(written_total, total_size)
        out_fh.flush()
        os.fsync(out_fh.fileno())
    return full_sha.hexdigest(), written_total


def pack_download(
    client: Any,
    code: str,
    outdir: Union[str, os.PathLike[str]] = ".",
    *,
    workers: int = 4,
    segments: int = 1,
    password: Optional[str] = None,
    verify_pubkey: Optional[str] = None,
    direct_unpack: bool = True,
    progress_callback: Optional[Callable[[int, Optional[int]], None]] = None,
) -> dict[str, Any]:
    """Download a `.gftpack` folder via zero-temp-disk `pwrite` (with RS healing) and verify SHA-256."""
    out_root = Path(outdir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    if direct_unpack and _can_direct_unpack(client):
        return _direct_pwrite_unpack(
            client,
            code,
            out_root,
            workers=workers,
            password=password,
            verify_pubkey=verify_pubkey,
            progress_callback=progress_callback,
        )

    with tempfile.TemporaryDirectory(prefix="gft-unpack-", dir=str(out_root)) as staging_str:
        staging = Path(staging_str)
        os.chmod(staging, 0o700)
        dl_results = client.download(
            code, staging, workers=workers, segments=segments, verify=True, password=password
        )
        dl_failed = [r for r in dl_results if not r.get("ok")]
        manifests = list(staging.rglob(f"*{MANIFEST_SUFFIX}"))
        if len(manifests) != 1:
            if dl_failed:
                raise GofileError(
                    "PARTIAL_FAILURE", f"{len(dl_failed)} pack files failed to download"
                )
            raise GofileError("SCHEMA_ERROR", "Expected exactly one .gftpack.json manifest")
        manifest = _load_manifest(manifests[0].read_bytes())
        if verify_pubkey:
            verify_manifest(manifest, verify_pubkey)

        orig_name = component(manifest["original_name"])
        final_path = out_root / orig_name
        if final_path.exists():
            raise GofileError("COLLISION", f"Destination already exists: {final_path}")

        try:
            part_paths, recovered_shards = _stage_pack_parts(staging, manifest)
        except GofileError:
            if dl_failed:
                # A download failure is the likelier cause than a damaged pack.
                raise GofileError(
                    "PARTIAL_FAILURE", f"{len(dl_failed)} pack files failed to download"
                ) from None
            raise

        with SafeStore(out_root, {"name": orig_name}) as store:
            full_hex, written_total = _assemble_staged_parts(
                store,
                part_paths,
                manifest["parts"],
                int(manifest["total_size"]),
                progress_callback,
            )
            expected_sha = manifest.get("sha256")
            if written_total != manifest["total_size"] or (
                isinstance(expected_sha, str) and expected_sha and full_hex != expected_sha
            ):
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", "Reassembled file failed SHA-256 verification")
            store.commit()

    result: dict[str, Any] = {
        "ok": True,
        "file": orig_name,
        "path": str(final_path),
        "size": written_total,
        "sha256": full_hex,
        "part_count": len(manifest["parts"]),
        "recovered_shards": recovered_shards,
        "zero_temp_disk": False,
        "verified": True,
    }
    if dl_failed and recovered_shards:
        result["warnings"] = [
            f"{len(dl_failed)} pack file(s) were unavailable and were healed from parity"
        ]
    return result
