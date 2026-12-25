"""WebDAV path resolution and XML response helpers."""

from email.utils import formatdate
from typing import Any, Optional

from gofile_tool.filesystem.paths import component, normalize_code
from gofile_tool.gateways.xml_codec import xml_esc


def _resolve_dav_path(
    client: Any, root_folder_id: str, rel_parts: list[str], end: float
) -> Optional[dict[str, Any]]:
    """Walk `rel_parts` under `root_folder_id` and return Gofile item dict or `None`."""
    cur_id = normalize_code(root_folder_id)
    resp = client.info(cur_id, page=1, page_size=1000, _end=end)
    cur_data: dict[str, Any] = resp["data"]
    for idx, seg in enumerate(rel_parts):
        want = component(seg)
        children = cur_data.get("children") or {}
        vals = children.values() if isinstance(children, dict) else children
        found: Optional[dict[str, Any]] = None
        for ch in vals:
            if component(ch.get("name")) == want:
                found = ch
                break
        if found is None:
            return None
        if idx < len(rel_parts) - 1:
            if found.get("type") != "folder":
                return None
            cur_data = client.info(
                normalize_code(str(found["id"])), page=1, page_size=1000, _end=end
            )["data"]
        else:
            if found.get("type") == "folder":
                return dict(
                    client.info(normalize_code(str(found["id"])), page=1, page_size=1000, _end=end)[
                        "data"
                    ]
                )
            return dict(found)
    return dict(cur_data)


def _dav_response_xml(href: str, item: dict[str, Any]) -> str:
    is_dir = item.get("type") == "folder"
    name = xml_esc(item.get("name") or "/")
    mtime = formatdate(float(item.get("createTime") or 0), usegmt=True)
    if is_dir:
        res_type = "<D:collection/>"
        size_xml = ""
    else:
        res_type = ""
        size_xml = f"<D:getcontentlength>{int(item.get('size') or 0)}</D:getcontentlength>"
    return (
        "<D:response>"
        f"<D:href>{xml_esc(href)}</D:href>"
        "<D:propstat><D:prop>"
        f"<D:displayname>{name}</D:displayname>"
        f"<D:resourcetype>{res_type}</D:resourcetype>"
        f"{size_xml}"
        f"<D:getlastmodified>{xml_esc(mtime)}</D:getlastmodified>"
        "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>"
        "</D:response>"
    )
