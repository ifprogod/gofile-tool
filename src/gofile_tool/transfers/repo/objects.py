"""Remote object reads and full folder listings."""

from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, normalize_code, trusted_download_url


def _read_remote_bytes(client: Any, item: dict[str, Any], end: float) -> bytes:
    raw_inline = item.get("_inline_bytes")
    if isinstance(raw_inline, bytes):
        return raw_inline
    url = trusted_download_url(item.get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}
    out = bytearray()
    with client.session() as s:
        with s.get(
            url, headers=headers, stream=True, timeout=client.remaining(end), allow_redirects=True
        ) as r:
            if r.status_code != 200:
                raise GofileError("NETWORK_ERROR", f"Repo object HTTP {r.status_code}")
            for chunk in r.iter_content(client.limiter.read_size()):
                client.remaining(end)
                if chunk:
                    client.limiter.consume(len(chunk), end, getattr(client, "cancel_event", None))
                    out.extend(chunk)
    return bytes(out)


def _list_folder_all(
    client: Any, folder_id: str, end: float
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Return `(subfolders_by_name, files_by_name)` for `folder_id`."""
    dirs: dict[str, str] = {}
    files: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    guard = NameGuard(client)
    page = 1
    while True:
        resp = client.info(normalize_code(folder_id), page=page, page_size=1000, _end=end)
        data = resp.get("data") or {}
        if data.get("type") != "folder":
            raise GofileError("INVALID_INPUT", "Repository target must be an owned Gofile folder")
        children = data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        fresh = 0
        for child in vals:
            cid = child.get("id")
            if not isinstance(cid, str) or cid in seen:
                continue
            seen.add(cid)
            fresh += 1
            if not guard.allows(child.get("name")):
                continue
            nm = str(child.get("name"))
            if child.get("type") == "folder":
                dirs.setdefault(nm, normalize_code(cid))
            elif child.get("type") == "file":
                files[nm] = child
        meta = resp.get("metadata") or {}
        if meta.get("hasNextPage") is False or fresh == 0 or len(children) < 1000:
            break
        page += 1
    return dirs, files
