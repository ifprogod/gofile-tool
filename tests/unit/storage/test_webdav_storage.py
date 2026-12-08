"""WebDAV storage backend against a fake session."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import BackupJob, _prune_storage
from gofile_tool.storage.webdav import WebDAVStorage


class _Response:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.closed = False

    def iter_content(self, size: int) -> Any:
        yield self.content

    def close(self) -> None:
        self.closed = True


class _Session:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.auth: Any = None
        self.statuses: dict[str, int] = {}
        self.calls: list[tuple[str, str]] = []

    def put(self, url: str, data: Any, timeout: float) -> _Response:
        self.calls.append(("PUT", url))
        if self.statuses.get("put"):
            return _Response(self.statuses["put"])
        self.objects[url] = data.read()
        return _Response(201)

    def get(self, url: str, stream: bool, timeout: float) -> _Response:
        self.calls.append(("GET", url))
        if self.statuses.get("get"):
            return _Response(self.statuses["get"])
        return _Response(200, self.objects.get(url, b""))

    def request(self, method: str, url: str, headers: dict[str, str], timeout: float) -> _Response:
        self.calls.append((method, url))
        if self.statuses.get("propfind"):
            return _Response(self.statuses["propfind"])
        # A tiny WebDAV collection model: every stored object below the requested
        # path, plus the collection itself.
        path = urlsplit(url).path
        entries: list[tuple[str, bool]] = [(path, True)]
        for stored in sorted(self.objects):
            stored_path = urlsplit(stored).path
            if stored_path != path and stored_path.startswith(path.rstrip("/") + "/"):
                entries.append((stored_path, False))
        parts = []
        for href, is_collection in entries:
            resource = "<d:collection/>" if is_collection else ""
            parts.append(
                f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>"
                f"<d:resourcetype>{resource}</d:resourcetype></d:prop></d:propstat></d:response>"
            )
        xml = (
            '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
            + "".join(parts)
            + "</d:multistatus>"
        )
        return _Response(207, xml.encode())

    def delete(self, url: str, timeout: float) -> _Response:
        self.calls.append(("DELETE", url))
        if self.statuses.get("delete"):
            return _Response(self.statuses["delete"])
        self.objects.pop(url, None)
        return _Response(204)

    def head(self, url: str, timeout: float) -> _Response:
        self.calls.append(("HEAD", url))
        return _Response(200 if url in self.objects else 404)


def test_webdav_storage_with_fake_session(tmp_path: Path) -> None:
    session = _Session()
    storage = WebDAVStorage("https://dav.example/root", username="u", password="p", session=session)
    assert session.auth == ("u", "p")
    src = tmp_path / "f"
    src.write_bytes(b"webdav")
    storage.upload(src, "file.bin")
    assert storage.exists("file.bin")
    out = tmp_path / "out"
    storage.download("file.bin", out)
    assert out.read_bytes() == b"webdav"
    # Full keys below the prefix, recursively; a missing prefix lists as empty.
    storage.upload(src, "prefix/sub/a.bin")
    assert storage.list() == ["file.bin", "prefix/sub/a.bin"]
    assert storage.list("prefix") == ["prefix/sub/a.bin"]
    assert storage.list("nope") == []
    storage.delete("file.bin")
    storage.delete("file.bin")
    session.statuses["put"] = 500
    with pytest.raises(GofileError):
        storage.upload(src, "x")
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    session.statuses["get"] = 404
    with pytest.raises(GofileError):
        storage.download("file.bin", out)
    session.statuses["propfind"] = 500
    with pytest.raises(GofileError):
        storage.list()
    session.statuses["propfind"] = 200
    session.request = lambda *args, **kwargs: _Response(200, b"not xml")  # type: ignore[assignment]
    with pytest.raises(GofileError):
        storage.list()
    session.statuses["delete"] = 500
    with pytest.raises(GofileError):
        storage.delete("file.bin")
    with pytest.raises(GofileError):
        WebDAVStorage("ftp://example")


def test_webdav_no_auth_and_empty_chunks(tmp_path: Path) -> None:
    class Response:
        status_code = 200
        content = b""

        def iter_content(self, size: int) -> Any:
            yield b""
            yield b"data"

        def close(self) -> None:
            return None

    class Session:
        def get(self, *args: Any, **kwargs: Any) -> Response:
            return Response()

    storage = WebDAVStorage("https://example.test", session=Session())
    target = tmp_path / "out"
    storage.download("x", target)
    assert target.read_bytes() == b"data"


class _DavResponse:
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


class _DavSession:
    """In-memory WebDAV tree; leaves are bytes, collections are dicts."""

    def __init__(self, tree: dict[str, Any], base: str = "/dav") -> None:
        self.tree = tree
        self.base = base
        self.statuses: dict[str, int] = {}
        self.deleted: list[str] = []
        self.responses: list[_DavResponse] = []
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
            return _DavResponse(self.statuses["propfind"])
        path = self._path(url)
        node = self._find(path)
        if node is None:
            return _DavResponse(404)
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
        return _DavResponse(207, xml.encode())

    def get(self, url: str, stream: bool, timeout: float) -> _DavResponse:
        if "get" in self.statuses:
            response = _DavResponse(self.statuses["get"])
        else:
            node = self._find(self._path(url))
            response = _DavResponse(200 if isinstance(node, bytes) else 404, node or b"")
        self.responses.append(response)
        if self.fail_stream:
            response._fail = True
        return response

    def put(self, url: str, data: Any, timeout: float) -> _DavResponse:
        if "put" in self.statuses:
            return _DavResponse(self.statuses["put"])
        self.tree[self._path(url).lstrip("/")] = data.read()
        return _DavResponse(201)

    def head(self, url: str, timeout: float) -> _DavResponse:
        if "head" in self.statuses:
            return _DavResponse(self.statuses["head"])
        return _DavResponse(200 if isinstance(self._find(self._path(url)), bytes) else 404)

    def delete(self, url: str, timeout: float) -> _DavResponse:
        if "delete" in self.statuses:
            return _DavResponse(self.statuses["delete"])
        path = self._path(url).strip("/")
        self.deleted.append(path)
        # A real server removes a collection and everything below it.
        parts = path.split("/")
        parent: Any = self.tree
        for part in parts[:-1]:
            parent = parent.get(part) if isinstance(parent, dict) else None
            if parent is None:
                return _DavResponse(404)
        if not isinstance(parent, dict) or parts[-1] not in parent:
            return _DavResponse(404)
        del parent[parts[-1]]
        return _DavResponse(204)


_DAV_TREE: dict[str, Any] = {
    "nightly": {
        "20260101T000000Z.tar.gz": b"one",
        "20260102T000000Z.tar.gz": b"two",
        "sub": {"deep.bin": b"deep"},
    },
    "nightly2": {"20260103T000000Z.tar.gz": b"other job"},
    "a b.tar": b"spaced",
}


def test_webdav_list_returns_recursive_full_keys() -> None:
    session = _DavSession(_DAV_TREE)
    session.duplicate = True
    storage = WebDAVStorage("https://dav.example/dav", session=session)
    assert storage.list() == [
        "a b.tar",
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260102T000000Z.tar.gz",
        "nightly/sub/deep.bin",
        "nightly2/20260103T000000Z.tar.gz",
    ]
    # The prefix collection itself and sibling collections are never returned.
    assert storage.list("nightly") == [
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260102T000000Z.tar.gz",
        "nightly/sub/deep.bin",
    ]
    assert storage.list("nightly/sub") == ["nightly/sub/deep.bin"]
    assert storage.list("nightly2") == ["nightly2/20260103T000000Z.tar.gz"]
    assert storage.list("missing") == []
    # A prefix naming one object lists that key (percent-decoded).
    session.duplicate = False
    assert storage.list("a b.tar") == ["a b.tar"]
    session.duplicate = True
    # A response naming a sibling collection must not leak into this prefix.
    session.extra = [("/nightly2/20260103T000000Z.tar.gz", False)]
    assert storage.list("nightly") == [
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260102T000000Z.tar.gz",
        "nightly/sub/deep.bin",
    ]
    assert storage._href_key("http://[bad") is None
    assert storage._href_key("/elsewhere/x") is None
    assert storage._href_key("/dav/a%20b.tar") == "a b.tar"


def test_webdav_retention_never_deletes_the_job_collection() -> None:
    session = _DavSession(_DAV_TREE)
    storage = WebDAVStorage("https://dav.example/dav", session=session)
    job = BackupJob("nightly", Path("."), "folder", retention=1)
    assert _prune_storage(storage, job) == ["nightly/20260101T000000Z.tar.gz"]
    assert session.deleted == ["nightly/20260101T000000Z.tar.gz"]
    # The collection and every remaining backup survive.
    assert set(session.tree) == {"nightly", "nightly2", "a b.tar"}
    assert set(session.tree["nightly"]) == {"20260102T000000Z.tar.gz", "sub"}


def test_webdav_download_is_symlink_safe_and_closes_responses(tmp_path: Path) -> None:
    session = _DavSession({"obj.bin": b"payload"})
    storage = WebDAVStorage("https://dav.example/dav", session=session)
    out = tmp_path / "out.bin"
    assert storage.download("obj.bin", out)["ok"] is True
    assert out.read_bytes() == b"payload"
    assert session.responses[-1].closed is True
    assert [item.name for item in tmp_path.iterdir()] == ["out.bin"]

    # A symlink leaf is refused and its target is untouched.
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"original")
    link = tmp_path / "link.bin"
    link.symlink_to(victim)
    with pytest.raises(GofileError) as caught:
        storage.download("obj.bin", link)
    assert caught.value.code == "UNSAFE_PATH"
    assert victim.read_bytes() == b"original"

    # A broken stream is a network error, leaves no temporary, and still closes.
    session.fail_stream = True
    with pytest.raises(GofileError) as broken:
        storage.download("obj.bin", tmp_path / "again.bin")
    assert broken.value.code == "NETWORK_ERROR"
    assert session.responses[-1].closed is True
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "link.bin",
        "out.bin",
        "victim.txt",
    ]


def test_webdav_status_mapping_and_session_ownership(tmp_path: Path) -> None:
    session = _DavSession({"obj.bin": b"payload"})
    storage = WebDAVStorage("https://dav.example/dav", session=session)
    out = tmp_path / "out.bin"
    expected = {
        403: ("ACCESS_DENIED", False),
        404: ("NOT_FOUND", False),
        429: ("RATE_LIMIT", True),
        500: ("NETWORK_ERROR", True),
    }
    for status, (code, retryable) in expected.items():
        session.statuses["get"] = status
        with pytest.raises(GofileError) as caught:
            storage.download("obj.bin", out)
        assert (caught.value.code, caught.value.retryable) == (code, retryable)
    session.statuses.pop("get")
    assert storage.exists("obj.bin") is True
    session.statuses["head"] = 404
    assert storage.exists("obj.bin") is False
    session.statuses["head"] = 204
    assert storage.exists("obj.bin") is True
    session.statuses["head"] = 503
    with pytest.raises(GofileError) as head:
        storage.exists("obj.bin")
    assert head.value.code == "NETWORK_ERROR" and head.value.retryable is True
    session.statuses["put"] = 401
    source = tmp_path / "src.bin"
    source.write_bytes(b"x")
    with pytest.raises(GofileError) as put:
        storage.upload(source, "obj.bin")
    assert put.value.code == "ACCESS_DENIED"
    session.statuses["delete"] = 502
    with pytest.raises(GofileError) as deleted:
        storage.delete("obj.bin")
    assert deleted.value.code == "NETWORK_ERROR"
    session.statuses["propfind"] = 403
    with pytest.raises(GofileError) as listed:
        storage.list()
    assert listed.value.code == "ACCESS_DENIED"

    # An injected session stays caller-owned; a created one is closed here.
    class _Owned:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    injected = _Owned()
    WebDAVStorage("https://dav.example/dav", session=injected).close()
    assert injected.closed is False
    owned = WebDAVStorage("https://dav.example/dav")
    owned.close()

    link = tmp_path / "src-link.bin"
    link.symlink_to(source)
    with pytest.raises(GofileError) as symlinked:
        WebDAVStorage("https://dav.example/dav", session=session).upload(link, "obj.bin")
    assert symlinked.value.code == "INVALID_INPUT"
