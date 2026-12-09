"""In-memory WebDAV session double: a tree of collections and byte leaves."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, unquote, urlsplit


class DavResponse:
    def __init__(self, status_code: int, content: bytes = b"", fail: bool = False) -> None:
        self.status_code = status_code
        self.content = content
        self.closed = False
        self._fail = fail

    def iter_content(self, size: int) -> Any:
        if self._fail:
            raise ConnectionError("stream broke")
        yield self.content

    def close(self) -> None:
        self.closed = True


class DavSession:
    """In-memory WebDAV tree; leaves are bytes, collections are dicts."""

    def __init__(self, tree: dict[str, Any], base: str = "/dav") -> None:
        self.tree = tree
        self.base = base
        self.statuses: dict[str, int] = {}
        self.deleted: list[str] = []
        self.responses: list[DavResponse] = []
        self.extra: list[tuple[str, bool]] = []
        self.duplicate = False
        self.fail_stream = False

    def _find(self, path: str) -> Any:
        node: Any = self.tree
        for part in [item for item in path.split("/") if item]:
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node

    def _path(self, url: str) -> str:
        return unquote(urlsplit(url).path)[len(self.base) :]

    def _href(self, path: str, is_collection: bool) -> str:
        return quote(self.base + path + ("/" if is_collection else ""))

    def request(self, method: str, url: str, headers: dict[str, str], timeout: float) -> Any:
        assert method == "PROPFIND" and headers["Depth"] == "1"
        if "propfind" in self.statuses:
            return DavResponse(self.statuses["propfind"])
        path = self._path(url)
        node = self._find(path)
        if node is None:
            return DavResponse(404)
        entries = [(path, isinstance(node, dict))]
        if isinstance(node, dict):
            for name, child in node.items():
                entries.append((f"{path}/{name}", isinstance(child, dict)))
        entries.extend(self.extra)
        parts = []
        for entry_path, is_collection in entries:
            resource = "<d:collection/>" if is_collection else ""
            parts.append(
                f"<d:response><d:href>{self._href(entry_path, is_collection)}</d:href>"
                f"<d:propstat><d:prop><d:resourcetype>{resource}</d:resourcetype>"
                "</d:prop></d:propstat></d:response>"
            )
            if self.duplicate:
                parts.append(parts[-1])
        # Responses without an href, and hrefs outside the base collection, are ignored.
        parts.append("<d:response><d:propstat/></d:response>")
        parts.append("<d:response><d:href>/elsewhere/evil.bin</d:href></d:response>")
        parts.append("<d:response><d:href>http://[bad</d:href></d:response>")
        parts.append("<d:responsedescription>ignored</d:responsedescription>")
        xml = (
            '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
            + "".join(parts)
            + "</d:multistatus>"
        )
        return DavResponse(207, xml.encode())

    def get(self, url: str, stream: bool, timeout: float) -> DavResponse:
        if "get" in self.statuses:
            response = DavResponse(self.statuses["get"])
        else:
            node = self._find(self._path(url))
            response = DavResponse(200 if isinstance(node, bytes) else 404, node or b"")
        self.responses.append(response)
        if self.fail_stream:
            response._fail = True
        return response

    def put(self, url: str, data: Any, timeout: float) -> DavResponse:
        if "put" in self.statuses:
            return DavResponse(self.statuses["put"])
        self.tree[self._path(url).lstrip("/")] = data.read()
        return DavResponse(201)

    def head(self, url: str, timeout: float) -> DavResponse:
        if "head" in self.statuses:
            return DavResponse(self.statuses["head"])
        return DavResponse(200 if isinstance(self._find(self._path(url)), bytes) else 404)

    def delete(self, url: str, timeout: float) -> DavResponse:
        if "delete" in self.statuses:
            return DavResponse(self.statuses["delete"])
        path = self._path(url).strip("/")
        self.deleted.append(path)
        # A real server removes a collection and everything below it.
        parts = path.split("/")
        parent: Any = self.tree
        for part in parts[:-1]:
            parent = parent.get(part) if isinstance(parent, dict) else None
            if parent is None:
                return DavResponse(404)
        if not isinstance(parent, dict) or parts[-1] not in parent:
            return DavResponse(404)
        del parent[parts[-1]]
        return DavResponse(204)


DAV_TREE: dict[str, Any] = {
    "nightly": {
        "20260101T000000Z.tar.gz": b"one",
        "20260102T000000Z.tar.gz": b"two",
        "sub": {"deep.bin": b"deep"},
    },
    "nightly2": {"20260103T000000Z.tar.gz": b"other job"},
    "a b.tar": b"spaced",
}
