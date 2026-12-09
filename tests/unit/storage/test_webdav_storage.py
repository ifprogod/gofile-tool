"""WebDAV storage uploads, authentication, downloads, and status mapping."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import BackupJob, _prune_storage
from gofile_tool.storage.webdav import WebDAVStorage
from tests.support.webdav import DAV_TREE, DavSession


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


def test_webdav_download_is_symlink_safe_and_closes_responses(tmp_path: Path) -> None:
    session = DavSession({"obj.bin": b"payload"})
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
    session = DavSession({"obj.bin": b"payload"})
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


def test_webdav_list_returns_recursive_full_keys() -> None:
    session = DavSession(DAV_TREE)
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
    session = DavSession(DAV_TREE)
    storage = WebDAVStorage("https://dav.example/dav", session=session)
    job = BackupJob("nightly", Path("."), "folder", retention=1)
    assert _prune_storage(storage, job) == ["nightly/20260101T000000Z.tar.gz"]
    assert session.deleted == ["nightly/20260101T000000Z.tar.gz"]
    # The collection and every remaining backup survive.
    assert set(session.tree) == {"nightly", "nightly2", "a b.tar"}
    assert set(session.tree["nightly"]) == {"20260102T000000Z.tar.gz", "sub"}
