"""Pack fixture helpers for an in-memory Gofile client double: manifests, parts, uploads."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from gofile_tool.transfers import pack


def pack_manifest_url(client: Any, code: str) -> str:
    for entry in client.folders[code]["children"].values():
        if entry["name"].endswith(".gftpack.json"):
            return str(entry["link"])
    raise AssertionError("manifest not found")


def read_manifest(client: Any, url: str) -> dict[str, Any]:
    return json.loads(client.http_blobs[url].decode("utf-8"))


def pack_part_urls(client: Any, code: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in client.folders[code]["children"].values():
        name = str(entry["name"])
        if ".part." in name or ".parity." in name:
            out[name] = str(entry["link"])
    return out


def upload_pack(
    client: Any,
    tmp_path: Path,
    *,
    name: str = "data.bin",
    size: int = 2 * 1024 * 1024 + 3333,
    parity_shards: int = 2,
    sign_private_key: str | None = None,
    chunk_size: int = 1024 * 1024,
) -> tuple[Path, str, str]:
    src = tmp_path / name
    src.write_bytes(os.urandom(size))
    up = pack.pack_upload(
        client,
        src,
        folder_id="root1",
        chunk_size=chunk_size,
        parity_shards=parity_shards,
        sign_private_key=sign_private_key,
    )
    code = str(up["pack_folder_id"])
    return src, code, pack_manifest_url(client, code)


def write_manifest(client: Any, url: str, doc: dict[str, Any]) -> None:
    client.http_blobs[url] = json.dumps(doc, indent=2).encode("utf-8")


def drop_remote(client: Any, code: str, suffix: str) -> str:
    """Remove one remote child whose name ends with `suffix` and return its URL."""
    for key, entry in list(client.folders[code]["children"].items()):
        if str(entry["name"]).endswith(suffix):
            del client.folders[code]["children"][key]
            return str(entry["link"])
    raise AssertionError(f"no remote child ending with {suffix}")
