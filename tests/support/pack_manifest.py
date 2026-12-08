"""Manifest lookup helpers for packs stored in an in-memory Gofile client double."""

from __future__ import annotations

import json
from typing import Any


def pack_manifest_url(client: Any, code: str) -> str:
    for entry in client.folders[code]["children"].values():
        if entry["name"].endswith(".gftpack.json"):
            return str(entry["link"])
    raise AssertionError("manifest not found")


def read_manifest(client: Any, url: str) -> dict[str, Any]:
    return json.loads(client.http_blobs[url].decode("utf-8"))
