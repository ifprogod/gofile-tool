"""Remote pack inspection without downloading the payload."""

import os
import time
from collections.abc import Mapping
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, trusted_download_url
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error
from gofile_tool.transfers.signing import SIGNATURE_FIELD, verify_manifest

from .common import MANIFEST_SUFFIX
from .manifest import _load_manifest


def _fetch_remote_bytes(client: Any, file_meta: Mapping[str, Any], end: float) -> bytes:
    url = trusted_download_url(file_meta.get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}

    def fetch(state: FetchState) -> bytes:
        """Fetch the whole remote object and return its bytes."""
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
                for chunk in r.iter_content(client.limiter.read_size()):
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


def _load_remote_manifest(
    client: Any,
    code: str,
    password: Optional[str],
    verify_pubkey: Optional[str],
    end: float,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Fetch, decode, and optionally verify the pack manifest; return it with the file index."""
    by_name = _index_remote_pack_files(client, code, password, end)
    manifest_items = [v for k, v in by_name.items() if k.endswith(MANIFEST_SUFFIX)]
    if len(manifest_items) != 1:
        raise GofileError("SCHEMA_ERROR", "Expected exactly one .gftpack.json manifest")
    manifest = _load_manifest(_fetch_remote_bytes(client, manifest_items[0], end))
    if verify_pubkey:
        verify_manifest(manifest, verify_pubkey)
    return manifest, by_name


def _shard_presence(
    client: Any,
    manifest: Mapping[str, Any],
    by_name: Mapping[str, Mapping[str, Any]],
    end: float,
) -> tuple[dict[str, dict[str, Any]], list[str], list[str]]:
    """Index every shard folder once and report `(present_by_name, missing_parts, missing_parity)`."""
    shard_cache: dict[str, dict[str, dict[str, Any]]] = {}

    def shard_meta(entry: Mapping[str, Any]) -> Optional[dict[str, Any]]:
        """Return the remote record for a manifest shard, or `None` when it is missing."""
        nm = component(entry["name"])
        scode = entry.get("shard_code")
        if isinstance(scode, str) and scode:
            if scode not in shard_cache:
                shard_cache[scode] = _index_remote_pack_files(client, scode, None, end)
            return shard_cache[scode].get(nm)
        meta = by_name.get(nm)
        return dict(meta) if meta is not None else None

    present: dict[str, dict[str, Any]] = {}
    missing_parts: list[str] = []
    for part in manifest["parts"]:
        meta = shard_meta(part)
        if meta is None:
            missing_parts.append(component(part["name"]))
        else:
            present[component(part["name"])] = meta
    missing_parity: list[str] = []
    for p_entry in manifest.get("parity") or []:
        meta = shard_meta(p_entry)
        if meta is None:
            missing_parity.append(component(p_entry["name"]))
        else:
            present[component(p_entry["name"])] = meta
    return present, missing_parts, missing_parity


def _compression_summary(
    manifest: Mapping[str, Any], parts: list[Mapping[str, Any]]
) -> Optional[dict[str, Any]]:
    """Summarize per-part codecs and wire sizes; `None` when the manifest records neither.

    `wire_bytes` stays absent until every compressed part records its wire size
    (plain parts contribute their size, which is their wire size by definition),
    so older manifests never gain a zero-filled or estimated field.
    """
    if not any(part.get("codec") or part.get("wire_size") is not None for part in parts):
        return None
    codec_counts: dict[str, int] = {}
    compressed = 0
    wire_bytes = 0
    wire_complete = True
    entries: list[dict[str, Any]] = []
    for part in parts:
        codec = part.get("codec")
        size = int(part["size"])
        entry: dict[str, Any] = {"name": part["name"], "size": size}
        if codec is not None:
            compressed += 1
            codec_counts[str(codec)] = codec_counts.get(str(codec), 0) + 1
            entry["codec"] = codec
            wire_size = part.get("wire_size")
            if wire_size is None:
                wire_complete = False
            else:
                wire_bytes += int(wire_size)
                entry["wire_size"] = int(wire_size)
        else:
            wire_bytes += size
        entries.append(entry)
    summary: dict[str, Any] = {
        "parts_compressed": compressed,
        "codec_counts": codec_counts,
    }
    if wire_complete:
        summary["wire_bytes"] = wire_bytes
    summary["total_size"] = manifest["total_size"]
    return {"summary": summary, "parts": entries}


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
    manifest, by_name = _load_remote_manifest(client, code, password, verify_pubkey, end)
    sig_verified = bool(verify_pubkey)

    _present, missing_parts, missing_parity = _shard_presence(client, manifest, by_name, end)
    parity_count = int(manifest.get("parity_shards") or 0)
    parity_list = manifest.get("parity") or []
    part_count = len(manifest["parts"])
    # Reed-Solomon needs any `part_count` intact shards, so lost parity shards reduce what the pack
    # can still heal as much as lost data parts do.
    intact_shards = (part_count - len(missing_parts)) + (len(parity_list) - len(missing_parity))
    healable = intact_shards >= part_count
    result: dict[str, Any] = {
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
    compression = _compression_summary(manifest, manifest["parts"])
    if compression is not None:
        result["compression"] = compression["summary"]
        result["parts"] = compression["parts"]
    return result
