"""Remote pack healing: rebuild missing shards from the local source or Reed-Solomon parity.

The public Gofile API exposes no repair or overwrite endpoint (see the API inventory), so healing
is client-side: every shard the manifest lists but the remote folders lack is uploaded again from
either the intact local original (`--source local`) or reconstructed from the pack's own parity
stripe (`--source parity`). Each attempt is journaled as `{code, part, state}` under the XDG state
directory so an interrupted heal can be inspected and rerun; the remote presence check is the source
of truth, which makes reruns naturally idempotent.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component
from gofile_tool.filesystem.source import open_source
from gofile_tool.telemetry import state_dir
from gofile_tool.transfers.aimd import gated, transfer_window
from gofile_tool.transfers.erasure import rs_encode, rs_reconstruct

from .compression import compress_from, decode_bytes
from .inspect import (
    _fetch_remote_bytes,
    _index_remote_pack_files,
    _load_remote_manifest,
    _shard_presence,
)
from .limits import MAX_PACK_WORKERS
from .transport import _can_stream_directly, _upload_raw_buffer, _upload_slice_zero_disk

HEAL_JOURNAL_NAME = "gft.heal.jsonl"
HEAL_SOURCES = ("auto", "local", "parity")
# Reed-Solomon reconstruction keeps the whole stripe (data + parity shards) in memory.
MAX_PARITY_HEAL_BYTES = 4 * (1 << 30)
_JOURNAL_LOCK = threading.Lock()
_JOURNAL_MAX_BYTES = 256 * 1024


def _journal_append(code: str, part: str, state: str) -> None:
    """Append one `{code, part, state}` heal intent; journal I/O is best-effort by design."""
    try:
        path = state_dir() / HEAL_JOURNAL_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": round(time.time(), 3), "code": code, "part": part, "state": state})
        with _JOURNAL_LOCK:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            if path.stat().st_size > _JOURNAL_MAX_BYTES:
                lines = path.read_text(encoding="utf-8").splitlines()[-256:]
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        # A full or read-only state directory must not fail the heal itself.
        return


def _validate_heal_args(
    source: str, source_file: str | os.PathLike[str] | None, workers: Any
) -> None:
    """Reject unknown sources, impossible worker counts, and missing local paths up front."""
    if source not in HEAL_SOURCES:
        raise GofileError("INVALID_INPUT", f"source must be one of {', '.join(HEAL_SOURCES)}")
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_PACK_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be 1..{MAX_PACK_WORKERS}")
    if source == "local" and not source_file:
        raise GofileError("INVALID_INPUT", "--source local requires --source-file ORIGINAL_FILE")


def _local_source_path(source_file: str | os.PathLike[str] | None, total_size: int) -> Path | None:
    """Resolve and size-check an explicitly given local original; any problem is fatal."""
    if not source_file:
        return None
    src = Path(source_file).expanduser()
    try:
        src = src.resolve(strict=True)
    except OSError:
        raise GofileError("INVALID_INPUT", f"--source-file not found: {source_file}") from None
    if not src.is_file() or src.is_symlink():
        raise GofileError("INVALID_INPUT", "--source-file must be a regular file")
    size = src.stat().st_size
    if size != total_size:
        raise GofileError(
            "INVALID_INPUT",
            f"--source-file size {size} does not match pack total_size {total_size}",
        )
    return src


def _parity_capacity(manifest: dict[str, Any]) -> tuple[bool, str]:
    """Report whether the parity stripe is declared and fits the in-memory reconstruction budget."""
    parity_count = int(manifest.get("parity_shards") or 0)
    shard_unit = int(manifest.get("shard_unit") or 0)
    if parity_count <= 0 or shard_unit <= 0 or not manifest.get("parity"):
        return False, "pack declares no Reed-Solomon parity"
    # Peak resident bytes: `rs_reconstruct` reuses intact data-shard objects
    # (no copy) and the fetched stripe is dropped before parity encoding, so
    # the payload set is one full stripe (data + parity). On top of that,
    # `_linear_combination` holds about four shard-sized GF temporaries (a
    # translated copy, two big-int operands, and the result buffer).
    budget = (len(manifest["parts"]) + parity_count + 4) * shard_unit
    if budget > MAX_PARITY_HEAL_BYTES:
        return False, (
            f"parity reconstruction peak needs {budget} bytes of RAM "
            f"(limit {MAX_PARITY_HEAL_BYTES}); use --source-file with the intact original"
        )
    return True, ""


def _choose_source(
    source: str,
    local_path: Path | None,
    manifest: dict[str, Any],
    healable: bool,
    required: bool,
) -> tuple[str, Path | None, str]:
    """Pick the heal source for the whole run: `(source_used, local_path, unavailable_reason)`."""
    if source in ("local", "auto") and local_path is not None:
        return "local", local_path, ""
    ok, reason = _parity_capacity(manifest)
    if ok and healable:
        return "parity", None, ""
    if not healable:
        reason = "intact shards are below the data shard count"
    if required and source == "parity":
        raise GofileError("INVALID_INPUT", f"parity heal unavailable: {reason}")
    if required:
        raise GofileError(
            "INVALID_INPUT",
            f"no usable heal source: {reason}; pass --source-file with the intact original",
        )
    return "none", None, reason


def _resolve_folder_id(client: Any, target: str, password: str | None = None) -> str:
    """Resolve a share code (or folder id) to the folder id used as an upload destination."""
    data = client.info(target, password=password).get("data") or {}
    folder_id = data.get("id")
    if not isinstance(folder_id, str) or not folder_id:
        raise GofileError("NOT_FOUND", f"Pack folder not found: {target}")
    return folder_id


def _fetch_present_shards(
    client: Any,
    manifest: dict[str, Any],
    present: dict[str, dict[str, Any]],
    end: float,
) -> list[bytes | None]:
    """Download every present shard (padded to `shard_unit`) as the reconstruction stripe."""
    shard_unit = int(manifest.get("shard_unit") or 0)
    parts = manifest["parts"]
    parity_list = manifest.get("parity") or []
    stripe: list[bytes | None] = [None] * (len(parts) + len(parity_list))
    for idx, part in enumerate(parts):
        meta = present.get(component(part["name"]))
        if meta is None:
            continue
        raw = _fetch_remote_bytes(client, meta, end)
        codec = part.get("codec")
        if codec:
            # Reconstruction runs on plaintext; the remote stores wire bytes.
            try:
                raw = decode_bytes(raw, str(codec))
            except GofileError:
                continue  # a corrupt present shard is treated as absent
        if hashlib.sha256(raw).hexdigest() != part["sha256"]:
            continue  # a corrupt present shard is treated as absent for reconstruction
        if len(raw) < shard_unit:
            raw = raw + bytes(shard_unit - len(raw))
        stripe[idx] = raw
    for p_entry in parity_list:
        meta = present.get(component(p_entry["name"]))
        if meta is None:
            continue
        raw = _fetch_remote_bytes(client, meta, end)
        if len(raw) == shard_unit and hashlib.sha256(raw).hexdigest() == p_entry["sha256"]:
            stripe[len(parts) + int(p_entry["index"])] = raw
    return stripe


def _upload_shard_bytes(
    client: Any,
    payload: bytes,
    name: str,
    folder_id: str,
    end: float,
    controller: Any,
) -> dict[str, Any]:
    """Upload one in-memory shard through the shared transport helper."""
    return gated(
        controller,
        _upload_raw_buffer,
        client,
        payload,
        name,
        folder_id,
        end,
        _can_stream_directly(client),
    )


def _upload_local_part(
    client: Any,
    src: Path,
    part: dict[str, Any],
    folder_id: str,
    end: float,
    controller: Any,
) -> None:
    """Upload one missing data part sliced from the local original, verifying its SHA-256."""
    name = component(part["name"])
    offset = int(part["offset"])
    length = int(part["size"])
    if length == 0:
        res = gated(
            controller,
            _upload_raw_buffer,
            client,
            b"",
            name,
            folder_id,
            end,
            _can_stream_directly(client),
        )
        if res["sha256"] != part["sha256"]:
            raise GofileError("INTEGRITY_ERROR", f"Local source part failed SHA-256: {name}")
        return
    codec = part.get("codec")
    if _can_stream_directly(client):
        res = gated(
            controller,
            _upload_slice_zero_disk,
            client,
            src,
            name,
            offset,
            length,
            folder_id,
            end,
            codec,
        )
        if res["sha256"] != part["sha256"]:
            raise GofileError("INTEGRITY_ERROR", f"Local source part failed SHA-256: {name}")
        return
    with tempfile.TemporaryDirectory(prefix="gft-heal-") as tmpdir:
        part_file = Path(tmpdir) / Path(name).name  # manifest names stay basenames
        if codec:
            # The manifest fixed the codec, so the re-upload always produces a
            # stream the download side can decode back to these plaintext bytes.
            with open_source(src) as rfh:
                rfh.seek(offset)
                plain_sha_hex, _wire_md5, _wire_len = compress_from(
                    rfh, length, str(codec), part_file
                )
            if plain_sha_hex != part["sha256"]:
                raise GofileError("INTEGRITY_ERROR", f"Local source part failed SHA-256: {name}")
        else:
            digest = hashlib.sha256()
            with open_source(src) as rfh, open(part_file, "wb") as wfh:
                rfh.seek(offset)
                remaining = length
                while remaining > 0:
                    chunk = rfh.read(min(1 << 20, remaining))
                    if not chunk:
                        raise GofileError("INTEGRITY_ERROR", "Source truncated during pack heal")
                    digest.update(chunk)
                    wfh.write(chunk)
                    remaining -= len(chunk)
            if digest.hexdigest() != part["sha256"]:
                raise GofileError("INTEGRITY_ERROR", f"Local source part failed SHA-256: {name}")
        gated(controller, client.upload, part_file, folder_id=folder_id, public=False)


def _rebuild_parity_from_local(
    client: Any,
    manifest: dict[str, Any],
    entry: dict[str, Any],
    src: Path,
    folder_id: str,
    end: float,
    controller: Any,
) -> None:
    """Rebuild one missing parity shard from the local original's stripe and upload it."""
    shard_unit = int(manifest.get("shard_unit") or 0)
    blocks: list[bytes] = []
    with open_source(src) as pfh:
        for part in manifest["parts"]:
            pfh.seek(int(part["offset"]))
            raw = pfh.read(int(part["size"]))
            if len(raw) < shard_unit:
                raw = raw + bytes(shard_unit - len(raw))
            blocks.append(raw)
    p_idx = int(entry["index"])
    rebuilt = rs_encode(blocks, int(manifest.get("parity_shards") or 0))[p_idx]
    expected = entry["sha256"]
    if len(rebuilt) != shard_unit or hashlib.sha256(rebuilt).hexdigest() != expected:
        raise GofileError(
            "INTEGRITY_ERROR", f"Local parity rebuild failed SHA-256: {entry['name']}"
        )
    _upload_shard_bytes(client, rebuilt, component(entry["name"]), folder_id, end, controller)


def pack_heal(
    client: Any,
    code: str,
    *,
    password: str | None = None,
    verify_pubkey: str | None = None,
    source: str = "auto",
    source_file: str | os.PathLike[str] | None = None,
    dry_run: bool = False,
    yes: bool = False,
    verify: bool = True,
    workers: int = 4,
    progress_callback: Callable[[int, int | None], None] | None = None,
) -> dict[str, Any]:
    """Plan and repair the missing shards of a remote `.gftpack`; `--dry-run` only prints the plan."""
    _validate_heal_args(source, source_file, workers)
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 3600))
    manifest, by_name = _load_remote_manifest(client, code, password, verify_pubkey, end)
    # An explicitly given local original is validated up front, even when there is nothing to heal.
    local_path = _local_source_path(source_file, int(manifest["total_size"]))
    entries = _entry_map(manifest)
    present, missing_parts, missing_parity = _shard_presence(client, manifest, by_name, end)
    missing_names = [
        name for name in (list(missing_parts) + list(missing_parity)) if name in entries
    ]
    missing_before = len(missing_names)
    part_count = len(manifest["parts"])
    parity_list = manifest.get("parity") or []
    intact_shards = (part_count - len(missing_parts)) + (len(parity_list) - len(missing_parity))
    healable = intact_shards >= part_count

    heal: dict[str, Any] = {
        "code": code,
        "missing_before": missing_before,
        "healable": healable,
        "plan": [],
    }
    if missing_before == 0:
        heal.update(source_used="none", healed=0, failed=0)
        if verify:
            heal["verify"] = {"missing_after": 0}
        return {"ok": True, "heal": heal}

    source_used, chosen_path, unavailable = _choose_source(
        source, local_path, manifest, healable, required=not dry_run
    )
    local_path = chosen_path
    heal["source_used"] = source_used
    heal["plan"] = [
        {
            "part": name,
            "kind": entries[name]["_kind"],
            "state": "missing",
            "source": source_used if source_used != "none" else "unavailable",
        }
        for name in missing_names
    ]
    if unavailable:
        heal["unavailable_reason"] = unavailable
    if dry_run:
        heal["dry_run"] = True
        heal["healed"] = 0
        heal["failed"] = 0
        return {"ok": True, "heal": heal}

    # `shard_code` is only recorded for auxiliary shard-account folders (see
    # `_prepare_shard_targets`): this primary client can read them but never
    # write. The dry-run preview above stays available; reject before any
    # upload is attempted.
    aux_missing = [name for name in missing_names if entries[name].get("shard_code")]
    if aux_missing:
        raise GofileError(
            "INVALID_INPUT",
            f"{len(aux_missing)} missing shard(s) live in auxiliary shard-account folders "
            "(shard_code set); pack-heal uploads with the primary account only — "
            "re-upload those shards with pack-upload's shard clients",
        )
    if not yes:
        raise GofileError(
            "INVALID_INPUT",
            "pack-heal re-uploads missing remote shards; pass --yes to proceed "
            "or --dry-run to preview",
        )

    target_cache: dict[str, str] = {}

    def target_folder(entry: dict[str, Any]) -> str:
        """Resolve the folder a shard belongs to (pack folder or its stripe folder)."""
        scode = entry.get("shard_code")
        key = str(scode) if isinstance(scode, str) and scode else code
        if key not in target_cache:
            target_cache[key] = _resolve_folder_id(client, key, password)
        return target_cache[key]

    for name in missing_names:
        _journal_append(code, name, "planned")

    failures: list[dict[str, str]] = []
    fail_lock = threading.Lock()
    healed_count = 0
    healed_lock = threading.Lock()
    local_ok = True
    local_lock = threading.Lock()
    total_bytes = sum(int(entries[name].get("size") or 0) for name in missing_names)
    done_bytes = 0
    done_lock = threading.Lock()

    def note_failure(name: str, exc: BaseException) -> None:
        """Record one failed shard and journal it as `failed`."""
        with fail_lock:
            failures.append({"part": name, "error": str(exc)})
        _journal_append(code, name, "failed")

    def note_success(name: str, nbytes: int) -> None:
        """Record one healed shard, journal it, and advance the progress counter."""
        nonlocal healed_count, done_bytes
        with healed_lock:
            healed_count += 1
        with done_lock:
            done_bytes += nbytes
            current = done_bytes
        _journal_append(code, name, "healed")
        if progress_callback is not None:
            progress_callback(current, total_bytes)

    controller = transfer_window(client, min(workers, missing_before), fresh=True)
    part_index = {component(p["name"]): idx for idx, p in enumerate(manifest["parts"])}

    if source_used == "local":
        local_src = cast(Path, local_path)

        def heal_local(name: str) -> None:
            """Slice, verify, and upload one missing shard from the local original."""
            nonlocal local_ok
            entry = entries[name]
            with local_lock:
                trusted = local_ok
            if not trusted:
                note_failure(
                    name,
                    GofileError("INTEGRITY_ERROR", "aborted: local source failed SHA-256"),
                )
                return
            try:
                if entry["_kind"] == "part":
                    _upload_local_part(
                        client, local_src, entry, target_folder(entry), end, controller
                    )
                else:
                    _rebuild_parity_from_local(
                        client, manifest, entry, local_src, target_folder(entry), end, controller
                    )
                note_success(name, int(entry.get("size") or 0))
            except GofileError as exc:
                if exc.code == "INTEGRITY_ERROR" and "SHA-256" in str(exc):
                    with local_lock:
                        local_ok = False
                note_failure(name, exc)
            except BaseException as exc:
                note_failure(name, exc)

        with ThreadPoolExecutor(max_workers=min(workers, missing_before)) as pool:
            list(pool.map(heal_local, missing_names))
    else:
        stripe = _fetch_present_shards(client, manifest, present, end)
        k = part_count
        m = int(manifest.get("parity_shards") or 0)
        shard_unit = int(manifest.get("shard_unit") or 0)
        data_blocks: list[bytes] = []
        parity_blocks: list[bytes] = []
        reconstruct_error: BaseException | None = None
        try:
            data_blocks = rs_reconstruct(stripe, k, m)
            # Drop the fetched stripe before encoding so the resident set is
            # data + parity, not stripe + data + parity.
            del stripe
            parity_blocks = rs_encode(data_blocks, m) if m else []
        except BaseException as exc:
            reconstruct_error = exc

        def heal_parity_source(name: str) -> None:
            """Upload one reconstructed shard (data part or parity block)."""
            if reconstruct_error is not None:
                note_failure(
                    name,
                    GofileError(
                        "INTEGRITY_ERROR",
                        f"parity reconstruction failed ({reconstruct_error})",
                    ),
                )
                return
            entry = entries[name]
            try:
                if entry["_kind"] == "part":
                    raw = data_blocks[part_index[name]][: int(entry["size"])]
                    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                        raise GofileError(
                            "INTEGRITY_ERROR", f"Reconstructed part failed SHA-256: {name}"
                        )
                else:
                    raw = parity_blocks[int(entry["index"])]
                    if len(raw) != shard_unit or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                        raise GofileError(
                            "INTEGRITY_ERROR", f"Reconstructed parity failed SHA-256: {name}"
                        )
                _upload_shard_bytes(client, raw, name, target_folder(entry), end, controller)
                note_success(name, int(entry.get("size") or 0))
            except BaseException as exc:
                note_failure(name, exc)

        with ThreadPoolExecutor(max_workers=min(workers, missing_before)) as pool:
            list(pool.map(heal_parity_source, missing_names))

    heal["healed"] = healed_count
    heal["failed"] = len(failures)
    if failures:
        heal["failures"] = failures
    if verify:
        _, after_parts, after_parity = _shard_presence(
            client, manifest, _index_remote_pack_files(client, code, password, end), end
        )
        heal["verify"] = {
            "missing_after": len(after_parts) + len(after_parity),
            "missing": list(after_parts) + list(after_parity),
        }
    return {"ok": not failures, "heal": heal}


def _entry_map(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index every manifest shard (data parts and parity) by its component name."""
    entries: dict[str, dict[str, Any]] = {}
    for part in manifest["parts"]:
        entry = dict(part)
        entry["_kind"] = "part"
        entries[component(part["name"])] = entry
    for p_entry in manifest.get("parity") or []:
        entry = dict(p_entry)
        entry["_kind"] = "parity"
        entries[component(p_entry["name"])] = entry
    return entries
