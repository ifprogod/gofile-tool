"""S3 object lookup, folder-chain creation, and content digests."""

import hashlib
from pathlib import Path
from typing import Any, Optional

from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.http_errors import SPOOL_CHUNK_BYTES


def _file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(SPOOL_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_s3_folder_chain(client: Any, root_id: str, dir_parts: list[str], end: float) -> str:
    cur_id = root_id
    for seg in dir_parts:
        want = component(seg)
        data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        sub_id: Optional[str] = None
        for ch in vals:
            if ch.get("type") == "folder" and component(ch.get("name")) == want:
                sub_id = normalize_code(str(ch["id"]))
                break
        if sub_id is None:
            created = client.manage("mkdir", cur_id, value=want)["data"]
            sub_id = normalize_code(str(created["id"]))
        cur_id = sub_id
    return cur_id


def _find_s3_key(client: Any, root_id: str, key: str, end: float) -> Optional[dict[str, Any]]:
    segs = [s for s in key.strip("/").split("/") if s]
    if not segs:
        return None
    cur_id = root_id
    for seg in segs[:-1]:
        want = component(seg)
        data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        nxt: Optional[str] = None
        for ch in vals:
            if ch.get("type") == "folder" and component(ch.get("name")) == want:
                nxt = normalize_code(str(ch["id"]))
                break
        if nxt is None:
            return None
        cur_id = nxt
    leaf = component(segs[-1])
    data = client.info(cur_id, page=1, page_size=1000, _end=end)["data"]
    children = data.get("children") or {}
    vals = children.values() if isinstance(children, dict) else children
    for ch in vals:
        if ch.get("type") == "file" and component(ch.get("name")) == leaf:
            return dict(ch)
    return None
