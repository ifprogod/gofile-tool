"""Remote pack inspection without downloading the payload."""

import os
import time
from typing import Any, Mapping, Optional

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
        """Report whether a manifest entry exists in its shard folder or the main folder."""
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
    # Reed-Solomon needs any `part_count` intact shards, so lost parity shards reduce what the pack
    # can still heal as much as lost data parts do.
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
