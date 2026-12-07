"""Git LFS Custom Transfer Agent (`gft git-lfs`) storing SHA-256 objects on Gofile.

Implements the official Git LFS JSON-Lines custom transfer protocol over `stdin`/`stdout`
(`init`, `upload`, `download`, `terminate`), sharding objects under `<folder_id>/<oid[:2]>/<oid>`
with full end-to-end SHA-256 (`oid`) verification.
"""

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Optional, TextIO

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code, trusted_download_url
from gofile_tool.filesystem.source import open_source

_OID_RE = re.compile(r"^[0-9a-f]{64}$")
_LFS_PAGE_SIZE = 1000
_LFS_MAX_PAGES = 10_000


def _iter_children(client: Any, folder_id: str, end: float) -> Any:
    """Yield every direct child of a folder, following pagination to the last page.

    A shard folder or object beyond the first page must never be reported as missing,
    and an existing shard must never be recreated because it sat on a later page.
    """
    seen: set[str] = set()
    for page in range(1, _LFS_MAX_PAGES + 1):
        j = client.info(folder_id, page=page, page_size=_LFS_PAGE_SIZE, _end=end)
        d = j["data"]
        children = d.get("children") or {}
        vals = list(children.values()) if isinstance(children, dict) else list(children)
        if not vals:
            return
        for ch in vals:
            cid = ch.get("id")
            if isinstance(cid, str):
                if cid in seen:
                    continue
                seen.add(cid)
            yield ch
        meta = j.get("metadata")
        meta = meta if isinstance(meta, dict) else {}
        more = meta.get("hasNextPage")
        if more is False:
            return
        if more is not True:
            total_pages = meta.get("totalPages")
            total = meta.get("totalCount", d.get("childrenCount"))
            if isinstance(total_pages, int) and page >= total_pages:
                return
            if isinstance(total, int) and len(seen) >= total:
                return
            if len(vals) < _LFS_PAGE_SIZE:
                return
    raise GofileError("SCHEMA_ERROR", "Git LFS listing exceeds the safety page limit")


def git_lfs_config_snippet(folder_id: str, *, remote: str = "origin") -> dict[str, Any]:
    """Return Git config commands to wire `gft git-lfs transfer` as a custom LFS agent."""
    norm_folder = normalize_code(folder_id)
    norm_remote = component(remote)
    commands = [
        "git config lfs.customtransfer.gofile.path gft",
        f'git config lfs.customtransfer.gofile.args "git-lfs {norm_folder} --lfs-mode transfer"',
        "git config lfs.customtransfer.gofile.concurrent false",
        "git config lfs.standalonetransferagent gofile",
        f"git config remote.{norm_remote}.lfsurl https://gofile.io/d/{norm_folder}",
    ]
    return {
        "ok": True,
        "agent": "gofile",
        "folder_id": norm_folder,
        "remote": norm_remote,
        "commands": commands,
    }


def _ensure_prefix_folder(client: Any, root_folder_id: str, prefix: str, end: float) -> str:
    for ch in _iter_children(client, root_folder_id, end):
        if ch.get("type") == "folder" and ch.get("name") == prefix:
            return normalize_code(str(ch["id"]))
    created = client.manage("mkdir", root_folder_id, value=prefix)["data"]
    return normalize_code(str(created["id"]))


def _find_lfs_object(
    client: Any, root_folder_id: str, oid: str, end: float
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    prefix = oid[:2]
    shard_id: Optional[str] = None
    for ch in _iter_children(client, root_folder_id, end):
        if ch.get("type") == "folder" and ch.get("name") == prefix:
            shard_id = normalize_code(str(ch["id"]))
            break
    if shard_id is None:
        return None, None
    for item in _iter_children(client, shard_id, end):
        if item.get("type") == "file" and item.get("name") == oid:
            return shard_id, dict(item)
    return shard_id, None


def _emit_jsonl(out_stream: TextIO, msg: dict[str, Any]) -> None:
    out_stream.write(json.dumps(msg, separators=(",", ":")) + "\n")
    out_stream.flush()


def run_git_lfs_agent(
    client_factory: Callable[[], Any],
    folder_id: str,
    in_stream: TextIO,
    out_stream: TextIO,
    *,
    staging_dir: Optional[os.PathLike[str]] = None,
) -> dict[str, int]:
    """Process a Git LFS custom transfer JSON-Lines session from `in_stream` to `out_stream`."""
    norm_folder = normalize_code(folder_id)
    client: Optional[Any] = None
    uploads = 0
    downloads = 0
    errors = 0

    own_temp: Optional[tempfile.TemporaryDirectory[str]] = None
    if staging_dir is None:
        own_temp = tempfile.TemporaryDirectory(prefix="gft-lfs-")
        work_dir = Path(own_temp.name)
    else:
        work_dir = Path(staging_dir).resolve()
        work_dir.mkdir(parents=True, exist_ok=True)

    try:
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            req = json.loads(line)
            event = req.get("event")
            if event == "init":
                try:
                    client = client_factory()
                    client.require_owner()
                    _emit_jsonl(out_stream, {})
                except Exception as exc:
                    _emit_jsonl(
                        out_stream,
                        {"error": {"code": 1, "message": str(exc)}},
                    )
                    errors += 1
                    break
            elif event == "terminate":
                break
            elif event == "upload":
                oid = str(req.get("oid") or "")
                size = int(req.get("size") or 0)
                src_path = Path(str(req.get("path") or ""))
                try:
                    if client is None:
                        raise GofileError("INVALID_INPUT", "Git LFS session not initialized")
                    if not _OID_RE.match(oid) or size < 0:
                        raise GofileError("INVALID_INPUT", f"Invalid Git LFS oid/size: {oid!r}")
                    sha = hashlib.sha256()
                    actual_size = 0
                    with open_source(src_path) as fh:
                        for buf in iter(lambda: fh.read(1 << 20), b""):
                            sha.update(buf)
                            actual_size += len(buf)
                    if actual_size != size or sha.hexdigest() != oid:
                        raise GofileError("INTEGRITY_ERROR", "Local file does not match LFS oid")
                    end = time.monotonic() + float(getattr(client, "deadline", 3600))
                    shard_id, existing = _find_lfs_object(client, norm_folder, oid, end)
                    if existing is None or int(existing.get("size") or -1) != size:
                        if shard_id is None:
                            shard_id = _ensure_prefix_folder(client, norm_folder, oid[:2], end)
                        tmp_named = work_dir / oid
                        tmp_named.write_bytes(src_path.read_bytes())
                        try:
                            client.upload(tmp_named, folder_id=shard_id, public=False)
                        finally:
                            tmp_named.unlink(missing_ok=True)
                    _emit_jsonl(
                        out_stream,
                        {
                            "event": "progress",
                            "oid": oid,
                            "bytesSoFar": size,
                            "bytesSinceLast": size,
                        },
                    )
                    _emit_jsonl(out_stream, {"event": "complete", "oid": oid})
                    uploads += 1
                except Exception as exc:
                    errors += 1
                    _emit_jsonl(
                        out_stream,
                        {
                            "event": "complete",
                            "oid": oid,
                            "error": {"code": 2, "message": str(exc)},
                        },
                    )
            elif event == "download":
                oid = str(req.get("oid") or "")
                size = int(req.get("size") or 0)
                try:
                    if client is None:
                        raise GofileError("INVALID_INPUT", "Git LFS session not initialized")
                    if not _OID_RE.match(oid) or size < 0:
                        raise GofileError("INVALID_INPUT", f"Invalid Git LFS oid/size: {oid!r}")
                    end = time.monotonic() + float(getattr(client, "deadline", 3600))
                    _, remote_obj = _find_lfs_object(client, norm_folder, oid, end)
                    if remote_obj is None:
                        raise GofileError("NOT_FOUND", f"LFS object not found on Gofile: {oid}")
                    url = trusted_download_url(remote_obj.get("link"))
                    headers = {
                        "Cookie": f"accountToken={client.token}",
                        "Accept-Encoding": "identity",
                    }
                    dst = work_dir / f"dl-{oid}"
                    sha = hashlib.sha256()
                    written = 0
                    with client.session() as s, open(dst, "wb") as out_fh:
                        with s.get(
                            url,
                            headers=headers,
                            stream=True,
                            timeout=client.remaining(end),
                            allow_redirects=True,
                        ) as r:
                            if r.status_code != 200:
                                raise GofileError("NETWORK_ERROR", f"LFS HTTP {r.status_code}")
                            for chunk in r.iter_content(1 << 20):
                                if chunk:
                                    sha.update(chunk)
                                    out_fh.write(chunk)
                                    written += len(chunk)
                    if written != size or sha.hexdigest() != oid:
                        dst.unlink(missing_ok=True)
                        raise GofileError("INTEGRITY_ERROR", "Downloaded LFS object failed SHA-256")
                    _emit_jsonl(
                        out_stream,
                        {
                            "event": "progress",
                            "oid": oid,
                            "bytesSoFar": written,
                            "bytesSinceLast": written,
                        },
                    )
                    _emit_jsonl(
                        out_stream,
                        {"event": "complete", "oid": oid, "path": str(dst)},
                    )
                    downloads += 1
                except Exception as exc:
                    errors += 1
                    _emit_jsonl(
                        out_stream,
                        {
                            "event": "complete",
                            "oid": oid,
                            "error": {"code": 2, "message": str(exc)},
                        },
                    )
            else:
                errors += 1
                _emit_jsonl(
                    out_stream,
                    {"error": {"code": 3, "message": f"Unsupported LFS event: {event!r}"}},
                )
    finally:
        if client is not None and hasattr(client, "close"):
            client.close()
        if own_temp is not None:
            own_temp.cleanup()

    return {"uploads": uploads, "downloads": downloads, "errors": errors}
