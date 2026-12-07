"""Zero-temp-disk chunked split-upload (`pack-upload`), direct-offset `pwrite` unpack (`pack-download`),
Reed-Solomon erasure parity healing, single-pass Merkle hashing, Ed25519 manifest signing, and
multi-account RAID-0 shard striping (`gftpack` v1 & v2).
"""

import hashlib
import io
import json
import os
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence, Union, cast

import requests
from requests_toolbelt.multipart.encoder import MultipartEncoder

from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code, trusted_download_url
from gofile_tool.filesystem.source import identity, open_source, unchanged
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.erasure import (
    MAX_DATA_SHARDS,
    MAX_PARITY_SHARDS,
    rs_encode,
    rs_reconstruct,
)
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error
from gofile_tool.transfers.signing import SIGNATURE_FIELD, sign_manifest, verify_manifest
from gofile_tool.transfers.upload import UPLOAD_URL, UploadMixin, _validated_upload_response
from gofile_tool.transfers.upload_regions import REGIONAL_UPLOAD_URLS, probe_fastest_region

MIN_CHUNK_BYTES = 1 * 1024 * 1024
DEFAULT_CHUNK_BYTES = 64 * 1024 * 1024
MAX_PACK_WORKERS = 256
MANIFEST_SUFFIX = ".gftpack.json"


class _SliceStream:
    """Bounded read-only view over `[offset, offset + length)` of an open file descriptor."""

    def __init__(
        self,
        fh: Any,
        offset: int,
        length: int,
        snapshot: dict[str, int],
        client: Any,
        end: float,
    ) -> None:
        self._fh = fh
        self._offset = offset
        self._length = length
        self._pos = 0
        self._snapshot = snapshot
        self._client = client
        self._end = end
        self.sha256 = hashlib.sha256()
        self.md5 = hashlib.md5(usedforsecurity=False)
        self._fh.seek(offset)

    @property
    def len(self) -> int:
        return self._length - self._pos

    def read(self, size: int = -1) -> bytes:
        self._client.remaining(self._end)
        unchanged(self._fh, self._snapshot)
        rem = self._length - self._pos
        if rem <= 0:
            return b""
        want = rem if (size is None or size < 0) else min(size, rem, 1 << 20)
        buf: bytes = self._fh.read(want)
        if not buf:
            raise GofileError("INTEGRITY_ERROR", "Source truncated during pack upload")
        self._pos += len(buf)
        self.sha256.update(buf)
        self.md5.update(buf)
        self._client.limiter.consume(
            len(buf), self._end, getattr(self._client, "cancel_event", None)
        )
        return buf


def _merkle_root(hex_digests: Sequence[str]) -> str:
    h = hashlib.sha256(b"GFTPACK-MERKLE-V2\n")
    for idx, digest in enumerate(hex_digests):
        h.update(f"{idx}:{digest}\n".encode("ascii"))
    return h.hexdigest()


def _resolve_upload_url(client: Any, end: float) -> str:
    region = getattr(client, "upload_region", "auto")
    if region == "auto":
        return UPLOAD_URL
    if region == "fastest":
        cached = getattr(client, "_resolved_upload_url", None)
        if not isinstance(cached, str) or not cached:
            _, cached = probe_fastest_region(
                client.session, timeout=min(4.0, client.remaining(end))
            )
            setattr(client, "_resolved_upload_url", cached)
        return cached
    return REGIONAL_UPLOAD_URLS[region]


def _can_stream_directly(client: Any) -> bool:
    if "upload" in getattr(client, "__dict__", {}):
        return False
    if getattr(type(client), "upload", None) is not UploadMixin.upload:
        return False
    return all(hasattr(client, attr) for attr in ("session", "remaining", "limiter", "deadline"))


def _upload_slice_zero_disk(
    client: Any,
    src: Path,
    part_name: str,
    offset: int,
    length: int,
    folder_id: str,
    end: float,
) -> dict[str, Any]:
    with open_source(src) as fh, client.session() as s:
        snap = identity(fh)
        stream = _SliceStream(fh, offset, length, snap, client, end)
        fields: dict[str, Any] = {
            "folderId": folder_id,
            "token": client.token,
            "file": (part_name, stream, "application/octet-stream"),
        }
        encoder = MultipartEncoder(fields)
        target_url = _resolve_upload_url(client, end)
        try:
            with s.post(
                target_url,
                data=encoder,
                headers={
                    "Content-Type": encoder.content_type,
                    "Authorization": "Bearer " + cast(str, client.token),
                },
                timeout=client.remaining(end),
                allow_redirects=False,
            ) as r:
                j = decode_response(r)
        except requests.RequestException:
            raise GofileError(
                "NETWORK_ERROR", "Pack part upload failed; completion is unknown."
            ) from None
        unchanged(fh, snap)
    d, _, _ = _validated_upload_response(j)
    remote_size = d.get("size")
    if remote_size is not None and remote_size != length:
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack part size mismatch")
    remote_md5 = d.get("md5")
    if isinstance(remote_md5, str) and remote_md5 and remote_md5.lower() != stream.md5.hexdigest():
        raise GofileError("INTEGRITY_ERROR", "Uploaded pack part MD5 mismatch")
    return {
        "file_id": d["id"],
        "md5": remote_md5 or stream.md5.hexdigest(),
        "sha256": stream.sha256.hexdigest(),
    }


def _upload_bytes_zero_disk(
    client: Any,
    payload: bytes,
    filename: str,
    folder_id: str,
    end: float,
    content_type: str = "application/json",
) -> dict[str, Any]:
    bio = io.BytesIO(payload)
    sha_hex = hashlib.sha256(payload).hexdigest()
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    fields: dict[str, Any] = {
        "folderId": folder_id,
        "token": client.token,
        "file": (filename, bio, content_type),
    }
    encoder = MultipartEncoder(fields)
    target_url = _resolve_upload_url(client, end)
    with client.session() as s:
        try:
            with s.post(
                target_url,
                data=encoder,
                headers={
                    "Content-Type": encoder.content_type,
                    "Authorization": "Bearer " + cast(str, client.token),
                },
                timeout=client.remaining(end),
                allow_redirects=False,
            ) as r:
                j = decode_response(r)
        except requests.RequestException:
            raise GofileError("NETWORK_ERROR", "Pack buffer upload failed") from None
    d, page, _ = _validated_upload_response(j)
    return {
        "file_id": d["id"],
        "page": page,
        "sha256": sha_hex,
        "md5": d.get("md5") or md5_hex,
    }


def _upload_raw_buffer(
    client: Any, payload: bytes, filename: str, folder_id: str, end: float, direct: bool
) -> dict[str, Any]:
    if direct:
        return _upload_bytes_zero_disk(
            client, payload, filename, folder_id, end, content_type="application/octet-stream"
        )
    sha_hex = hashlib.sha256(payload).hexdigest()
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    with tempfile.TemporaryDirectory(prefix="gft-pack-buf-") as tmpdir:
        pfile = Path(tmpdir) / filename
        pfile.write_bytes(payload)
        res = client.upload(pfile, folder_id=folder_id, public=False)
    return {
        "file_id": res["file_id"],
        "page": res.get("link") or res.get("page"),
        "sha256": sha_hex,
        "md5": res.get("md5") or md5_hex,
    }


def _upload_raw_file(
    client: Any, src: Path, filename: str, folder_id: str, end: float, direct: bool
) -> dict[str, Any]:
    """Upload a local file without loading it into memory (used by the gateways)."""
    size = src.stat().st_size
    if size == 0:
        return _upload_raw_buffer(client, b"", filename, folder_id, end, direct)
    sha = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)
    with open(src, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
            md5.update(chunk)
    if direct:
        res = _upload_slice_zero_disk(client, src, filename, 0, size, folder_id, end)
        page = None
    else:
        with tempfile.TemporaryDirectory(prefix="gft-raw-") as tmpdir:
            named = Path(tmpdir) / filename
            try:
                os.link(src, named)
            except OSError:
                shutil.copyfile(src, named)
            res = client.upload(named, folder_id=folder_id, public=False)
        page = res.get("link") or res.get("page")
    return {
        "file_id": res["file_id"],
        "page": page,
        "sha256": sha.hexdigest(),
        "md5": md5.hexdigest(),
    }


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
    progress_callback: Optional[Callable[[int, Optional[int]], None]] = None,
) -> dict[str, Any]:
    """Split `source_path` into verified parts (+ optional RS parity & signature) and upload."""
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
    base_name = component(src.name)

    if not client.token:
        client.new_account()
    parent_folder = normalize_code(folder_id) if folder_id else None
    if not parent_folder:
        acc = client.manage("account")
        parent_folder = normalize_code(acc["data"]["rootFolder"])

    pack_folder_resp = client.manage("mkdir", parent_folder, value=f"{base_name}.gftpack")
    pack_folder_id = normalize_code(pack_folder_resp["data"]["id"])

    with open_source(src) as stat_fh:
        total_size = os.fstat(stat_fh.fileno()).st_size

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
            # Reed-Solomon parity needs at most MAX_DATA_SHARDS data shards.  Raise the chunk
            # size to the smallest whole MiB that keeps the pack within the limit instead of
            # refusing the upload; every part records its own offset/size in the manifest.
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

    shard_targets = _prepare_shard_targets(client, shard_clients, base_name, pack_folder_id)
    end = time.monotonic() + float(getattr(client, "deadline", 3600))
    parts_meta: dict[int, dict[str, Any]] = {}
    errors: list[BaseException] = []
    lock = threading.Lock()
    done_bytes = 0

    def upload_part(spec: tuple[int, int, int]) -> None:
        nonlocal done_bytes
        if errors:
            return
        idx, offset, length = spec
        part_name = f"{base_name}.part.{idx:06d}"
        s_client, s_folder, s_code = shard_targets[idx % len(shard_targets)]
        direct = _can_stream_directly(s_client)
        try:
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
                part_sha_hex = res["sha256"]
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
                    res = gated(
                        controller, s_client.upload, part_file, folder_id=s_folder, public=False
                    )
                    part_sha_hex = part_sha.hexdigest()
            entry: dict[str, Any] = {
                "index": idx,
                "name": part_name,
                "offset": offset,
                "size": length,
                "sha256": part_sha_hex,
                "md5": res.get("md5"),
                "file_id": res["file_id"],
            }
            if s_code is not None:
                entry["shard_code"] = s_code
            with lock:
                parts_meta[idx] = entry
                done_bytes += length
                current_done = done_bytes
            if progress_callback is not None:
                progress_callback(current_done, total_size)
        except BaseException as exc:
            with lock:
                if not errors:
                    errors.append(exc)

    controller = transfer_window(client, min(workers, len(part_specs)))
    with ThreadPoolExecutor(max_workers=min(workers, len(part_specs))) as pool:
        list(pool.map(upload_part, part_specs))
    if errors:
        raise errors[0]

    ordered_parts = [parts_meta[i] for i in range(len(part_specs))]
    merkle_hex = _merkle_root([p["sha256"] for p in ordered_parts])

    parity_entries: list[dict[str, Any]] = []
    shard_unit = chunk_size if total_size > 0 else 0
    if parity_shards > 0 and shard_unit > 0:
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
            p_client, p_folder, p_code = shard_targets[
                (len(part_specs) + p_idx) % len(shard_targets)
            ]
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
    if sign_private_key:
        manifest = sign_manifest(manifest, sign_private_key)

    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
    manifest_filename = base_name + MANIFEST_SUFFIX
    if _can_stream_directly(client):
        mres = _upload_bytes_zero_disk(
            client, manifest_bytes, manifest_filename, pack_folder_id, end
        )
    else:
        with tempfile.TemporaryDirectory(prefix="gft-pack-manifest-") as mdir:
            mpath = Path(mdir) / manifest_filename
            mpath.write_bytes(manifest_bytes)
            mres = client.upload(mpath, folder_id=pack_folder_id, public=False)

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
    }


def _manifest_error(detail: str) -> GofileError:
    return GofileError("SCHEMA_ERROR", f"Unsupported or malformed gftpack manifest: {detail}")


def _optional_str(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _is_count(value: Any) -> bool:
    return type(value) is int and value >= 0


def _validate_manifest_schema(manifest: Any) -> dict[str, Any]:
    """Validate a `.gftpack.json` document; every structural defect is a `SCHEMA_ERROR`.

    A manifest drives offsets, sizes and shard selection, so anything that would later
    raise `KeyError`/`TypeError` (or write outside the intended layout) is rejected here.
    """
    if (
        not isinstance(manifest, dict)
        or manifest.get("pack_version") not in (1, 2)
        or type(manifest["pack_version"]) is not int
        or not isinstance(manifest.get("parts"), list)
        or not isinstance(manifest.get("original_name"), str)
        or not manifest["original_name"]
        or not _is_count(manifest.get("total_size"))
    ):
        raise GofileError("SCHEMA_ERROR", "Unsupported or malformed gftpack manifest")
    parts: list[Any] = manifest["parts"]
    part_count = manifest.get("part_count")
    if part_count is not None and (type(part_count) is not int or part_count != len(parts)):
        raise _manifest_error("part_count does not match the parts list")
    names: set[str] = set()
    cursor = 0
    for position, part in enumerate(parts):
        if not isinstance(part, dict):
            raise _manifest_error(f"part #{position} is not an object")
        name = part.get("name")
        if (
            not isinstance(name, str)
            or not name
            or not _is_count(part.get("size"))
            or not _is_count(part.get("offset"))
            or not isinstance(part.get("sha256"), str)
            or not part["sha256"]
            or not _optional_str(part.get("shard_code"))
            or name in names
        ):
            raise _manifest_error(f"part #{position} has missing, malformed or duplicate fields")
        if part["offset"] != cursor:
            raise _manifest_error(f"part #{position} does not start at offset {cursor}")
        cursor += part["size"]
        names.add(name)
    if cursor != manifest["total_size"]:
        raise _manifest_error("parts do not cover total_size")
    for field in ("sha256", "merkle_sha256"):
        if not _optional_str(manifest.get(field)):
            raise _manifest_error(f"{field} must be a string")
    if manifest.get("chunk_size") is not None and not _is_count(manifest["chunk_size"]):
        raise _manifest_error("chunk_size must be a non-negative integer")
    parity_count = manifest.get("parity_shards")
    if parity_count is not None and not _is_count(parity_count):
        raise _manifest_error("parity_shards must be a non-negative integer")
    parity_list = manifest.get("parity")
    if parity_list is not None and not isinstance(parity_list, list):
        raise _manifest_error("parity must be a list")
    if parity_count and not parity_list:
        raise _manifest_error("parity_shards declared without parity entries")
    if parity_list:
        shard_unit = manifest.get("shard_unit")
        if type(shard_unit) is not int or shard_unit <= 0:
            raise _manifest_error("parity entries require a positive shard_unit")
        if parity_count != len(parity_list):
            raise _manifest_error("parity_shards does not match the parity entries")
        if len(parts) > MAX_DATA_SHARDS or parity_count > MAX_PARITY_SHARDS:
            raise _manifest_error("shard counts exceed the Reed-Solomon limits")
        if any(part["size"] > shard_unit for part in parts):
            raise _manifest_error("a part is larger than shard_unit")
        indices: set[int] = set()
        for position, entry in enumerate(parity_list):
            if not isinstance(entry, dict):
                raise _manifest_error(f"parity #{position} is not an object")
            index = entry.get("index")
            pname = entry.get("name")
            if (
                type(index) is not int
                or not 0 <= index < parity_count
                or index in indices
                or not isinstance(pname, str)
                or not pname
                or pname in names
                or type(entry.get("size")) is not int
                or entry["size"] != shard_unit
                or not isinstance(entry.get("sha256"), str)
                or not entry["sha256"]
                or not _optional_str(entry.get("shard_code"))
            ):
                raise _manifest_error(
                    f"parity #{position} has missing, malformed or duplicate fields"
                )
            indices.add(index)
            names.add(pname)
    return manifest


def _load_manifest(raw: bytes) -> dict[str, Any]:
    """Decode and validate a `.gftpack.json` payload; malformed input is a `SCHEMA_ERROR`."""
    try:
        document = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise _manifest_error(f"not valid UTF-8 JSON ({exc})") from None
    return _validate_manifest_schema(document)


def _fetch_remote_bytes(client: Any, file_meta: Mapping[str, Any], end: float) -> bytes:
    url = trusted_download_url(file_meta.get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}

    def fetch(state: FetchState) -> bytes:
        buf = bytearray()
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
                    raise transient_status_error(r.status_code, "Remote fetch")
                for chunk in r.iter_content(1 << 20):
                    client.remaining(end)
                    if chunk:
                        client.limiter.consume(
                            len(chunk), end, getattr(client, "cancel_event", None)
                        )
                        buf.extend(chunk)
        return bytes(buf)

    return fetch_with_retries(client, end, fetch, "Remote fetch")


def _can_direct_unpack(client: Any) -> bool:
    from gofile_tool.transfers.download import DownloadMixin

    if "download" in getattr(client, "__dict__", {}):
        return False
    if getattr(type(client), "download", None) is not DownloadMixin.download:
        return False
    return (
        hasattr(os, "pwrite")
        and hasattr(client, "walk")
        and hasattr(client, "session")
        and hasattr(client, "remaining")
        and hasattr(client, "limiter")
    )


def _index_remote_pack_files(
    client: Any, code: str, password: Optional[str], end: float
) -> dict[str, dict[str, Any]]:
    files = client.walk(code, password=password, _end=end)
    by_name: dict[str, dict[str, Any]] = {}
    for item in files:
        nm = item.get("name")
        if isinstance(nm, str):
            by_name[component(nm)] = item
    return by_name


def pack_inspect(
    client: Any,
    code: str,
    *,
    password: Optional[str] = None,
    verify_pubkey: Optional[str] = None,
) -> dict[str, Any]:
    """Inspect a remote `.gftpack` manifest and shard availability without downloading data."""
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 300))
    by_name = _index_remote_pack_files(client, code, password, end)
    manifest_items = [v for k, v in by_name.items() if k.endswith(MANIFEST_SUFFIX)]
    if len(manifest_items) != 1:
        raise GofileError("SCHEMA_ERROR", "Expected exactly one .gftpack.json manifest")
    raw_manifest = _fetch_remote_bytes(client, manifest_items[0], end)
    manifest = _load_manifest(raw_manifest)
    sig_verified = False
    if verify_pubkey:
        verify_manifest(manifest, verify_pubkey)
        sig_verified = True

    shard_cache: dict[str, dict[str, dict[str, Any]]] = {}

    def shard_present(entry: Mapping[str, Any]) -> bool:
        nm = component(entry["name"])
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode:
            if scode not in shard_cache:
                shard_cache[scode] = _index_remote_pack_files(client, scode, None, end)
            return nm in shard_cache[scode]
        return nm in by_name

    missing_parts: list[str] = []
    for part in manifest["parts"]:
        if not shard_present(part):
            missing_parts.append(component(part["name"]))

    parity_count = int(manifest.get("parity_shards") or 0)
    parity_list: list[dict[str, Any]] = manifest.get("parity") or []
    missing_parity: list[str] = []
    for p_entry in parity_list:
        if not shard_present(p_entry):
            missing_parity.append(component(p_entry["name"]))
    part_count = len(manifest["parts"])
    # Reed-Solomon needs any `part_count` intact shards, so lost parity shards
    # reduce what the pack can still heal just as lost data parts do.
    intact_shards = (part_count - len(missing_parts)) + (len(parity_list) - len(missing_parity))
    healable = intact_shards >= part_count
    return {
        "ok": True,
        "pack_version": manifest["pack_version"],
        "original_name": manifest["original_name"],
        "total_size": manifest["total_size"],
        "sha256": manifest.get("sha256"),
        "merkle_sha256": manifest.get("merkle_sha256"),
        "part_count": part_count,
        "parity_shards": parity_count,
        "parity_present": len(parity_list) - len(missing_parity),
        "intact_shards": intact_shards,
        "missing_parts": missing_parts,
        "missing_parity": missing_parity,
        "healable": healable,
        "signed": SIGNATURE_FIELD in manifest,
        "signature_verified": sig_verified,
    }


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

    shard_folders: dict[str, dict[str, dict[str, Any]]] = {}
    for entry in [*parts_list, *parity_list]:
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode and scode not in shard_folders:
            shard_folders[scode] = _index_remote_pack_files(client, scode, None, end)

    def resolve_remote(entry: dict[str, Any]) -> Optional[dict[str, Any]]:
        nm = component(entry["name"])
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode:
            return shard_folders.get(scode, {}).get(nm)
        return by_name.get(nm)

    pwrite_fn = getattr(os, "pwrite")
    pread_fn = getattr(os, "pread")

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
                        part_sha = hashlib.sha256()
                        written = 0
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
                                for chunk in r.iter_content(1 << 20):
                                    client.remaining(end)
                                    if chunk:
                                        if written + len(chunk) > expected_size:
                                            raise GofileError(
                                                "INTEGRITY_ERROR", "Part exceeded size"
                                            )
                                        client.limiter.consume(
                                            len(chunk), end, getattr(client, "cancel_event", None)
                                        )
                                        pwrite_fn(rw_fd, chunk, offset + written)
                                        part_sha.update(chunk)
                                        written += len(chunk)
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

            controller = transfer_window(client, min(workers, max(1, len(parts_list))))
            with ThreadPoolExecutor(max_workers=min(workers, max(1, len(parts_list)))) as pool:
                list(pool.map(stream_part, list(enumerate(parts_list))))
            if fatal_errors:
                raise fatal_errors[0]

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
                    if (
                        len(p_raw) == shard_unit
                        and hashlib.sha256(p_raw).hexdigest() == p_entry["sha256"]
                    ):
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

            os.fsync(rw_fd)
        except BaseException:
            store.remove(".part")
            raise
        finally:
            os.close(rw_fd)

        expected_full_sha = manifest.get("sha256")
        computed_sha = hashlib.sha256()
        with store.open(".part") as vfh:
            for chunk in iter(lambda: vfh.read(1 << 20), b""):
                computed_sha.update(chunk)
        full_hex = computed_sha.hexdigest()
        if (
            isinstance(expected_full_sha, str)
            and expected_full_sha
            and full_hex != expected_full_sha
        ):
            store.remove(".part")
            raise GofileError("INTEGRITY_ERROR", "Reassembled file failed SHA-256 verification")
        expected_merkle = manifest.get("merkle_sha256")
        if isinstance(expected_merkle, str) and expected_merkle:
            if _merkle_root([p["sha256"] for p in parts_list]) != expected_merkle:
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", "Manifest Merkle root mismatch")
        store.commit()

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


def _staged_part_matches(path: Path, part: Mapping[str, Any]) -> bool:
    """Return True when the staged file has the size and SHA-256 the manifest records."""
    if path.stat().st_size != int(part["size"]):
        return False
    digest = hashlib.sha256()
    with open_source(path) as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == str(part["sha256"])


def _stage_pack_parts(staging: Path, manifest: Mapping[str, Any]) -> tuple[list[Path], int]:
    """Return the staged file of every data part, healing missing or corrupt ones from parity.

    Without parity the historical errors are preserved (`Missing pack part` / `Corrupt pack
    part`); with parity the pack is rebuilt exactly like the zero-temp-disk path does, so a
    client without `os.pwrite` (for example on Windows) can still recover a damaged pack.
    """
    parts_list: list[dict[str, Any]] = manifest["parts"]
    parity_count = int(manifest.get("parity_shards") or 0)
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
    if not failed_indices:
        return [p for p in staged if p is not None], 0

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
        raw = path.read_bytes()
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
        target.write_bytes(actual)
        staged[idx] = target
    return [p for p in staged if p is not None], len(failed_indices)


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

        full_sha = hashlib.sha256()
        written_total = 0
        with SafeStore(out_root, {"name": orig_name}) as store:
            with store.open(".part", "wb") as out_fh:
                for part_path, part in zip(part_paths, manifest["parts"]):
                    with open_source(part_path) as pfh:
                        for chunk in iter(lambda: pfh.read(1 << 20), b""):
                            full_sha.update(chunk)
                            out_fh.write(chunk)
                            written_total += len(chunk)
                    if progress_callback is not None:
                        progress_callback(written_total, int(manifest["total_size"]))
                out_fh.flush()
                os.fsync(out_fh.fileno())
            expected_sha = manifest.get("sha256")
            if written_total != manifest["total_size"] or (
                isinstance(expected_sha, str)
                and expected_sha
                and full_sha.hexdigest() != expected_sha
            ):
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", "Reassembled file failed SHA-256 verification")
            store.commit()

    result: dict[str, Any] = {
        "ok": True,
        "file": orig_name,
        "path": str(final_path),
        "size": written_total,
        "sha256": full_sha.hexdigest(),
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
