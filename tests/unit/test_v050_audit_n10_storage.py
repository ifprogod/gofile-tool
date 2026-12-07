"""N-10 audit round: storage-plugin `list()` contract, safe downloads, retention pruning."""

from __future__ import annotations

import errno
import stat
import sys
import types
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, unquote, urlsplit

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs import backup_spec
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _close_storage,
    _is_storage_backup,
    _prune_storage,
    _run_storage_backup,
    _storage_backup_keys,
    run_restore_drill,
)
from gofile_tool.storage.base import regular_source, temporary_sibling
from gofile_tool.storage.local import LocalStorage
from gofile_tool.storage.s3 import S3Storage, _s3_error
from gofile_tool.storage.sftp import SFTPStorage
from gofile_tool.storage.webdav import WebDAVStorage

# --------------------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------------------


def test_storage_helpers_reject_symlinks_and_randomize_temporaries(tmp_path: Path) -> None:
    first = temporary_sibling(tmp_path / "a.tar")
    second = temporary_sibling(tmp_path / "a.tar")
    assert first.name.startswith(".a.tar.") and first.name.endswith(".part")
    assert first != second and first.parent == tmp_path
    regular = tmp_path / "f.bin"
    regular.write_bytes(b"x")
    assert regular_source(regular) == regular
    link = tmp_path / "link.bin"
    link.symlink_to(regular)
    for bad in (link, tmp_path / "missing.bin", tmp_path):
        with pytest.raises(GofileError) as caught:
            regular_source(bad)
        assert caught.value.code == "INVALID_INPUT"


# --------------------------------------------------------------------------------------
# WebDAV
# --------------------------------------------------------------------------------------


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


# --------------------------------------------------------------------------------------
# SFTP
# --------------------------------------------------------------------------------------


class _Attr:
    def __init__(self, filename: str, mode: int) -> None:
        self.filename = filename
        self.st_mode = mode


class _Sftp:
    """In-memory SFTP tree; leaves are bytes (regular) or an int mode (special)."""

    def __init__(self, tree: dict[str, Any]) -> None:
        self.tree = tree
        self.files: dict[str, bytes] = {}
        self.include_dots = False
        self.duplicate = False
        self.stat_error: Optional[Exception] = None
        self.list_error: Optional[Exception] = None
        self.get_makes_directory = False

    def _find(self, path: str) -> Any:
        node: Any = self.tree
        for part in [item for item in path.split("/") if item and item != "."]:
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node

    def _mode(self, child: Any) -> int:
        if isinstance(child, dict):
            return stat.S_IFDIR | 0o755
        if isinstance(child, bytes):
            return stat.S_IFREG | 0o644
        return int(child)

    def listdir_attr(self, path: str) -> list[Any]:
        if self.list_error is not None:
            raise self.list_error
        node = self._find(path)
        if not isinstance(node, dict):
            raise FileNotFoundError(errno.ENOENT, path)
        entries = [_Attr(name, self._mode(child)) for name, child in node.items()]
        if self.include_dots:
            entries.extend([_Attr(".", stat.S_IFDIR | 0o755), _Attr("..", stat.S_IFDIR | 0o755)])
        return entries + entries if self.duplicate else entries

    def stat(self, path: str) -> _Attr:
        if self.stat_error is not None:
            raise self.stat_error
        node = self._find(path)
        if node is None:
            raise FileNotFoundError(errno.ENOENT, path)
        return _Attr(path.rsplit("/", 1)[-1], self._mode(node))

    def put(self, local: str, remote: str) -> None:
        self.files[remote] = Path(local).read_bytes()

    def get(self, remote: str, local: str) -> None:
        if remote not in self.files:
            raise FileNotFoundError(errno.ENOENT, remote)
        if self.get_makes_directory:
            Path(local).mkdir()
            return
        Path(local).write_bytes(self.files[remote])

    def remove(self, remote: str) -> None:
        self.files.pop(remote, None)


_SFTP_TREE: dict[str, Any] = {
    "job": {
        "a.tar": b"1",
        "sub": {"deep.bin": b"2"},
        "link": stat.S_IFLNK | 0o777,
        "sock": stat.S_IFSOCK | 0o600,
    },
    "job2": {"b.tar": b"3"},
    "loose.txt": b"4",
}


def test_sftp_list_returns_recursive_regular_files() -> None:
    client = _Sftp(_SFTP_TREE)
    client.include_dots = True
    client.duplicate = True
    storage = SFTPStorage("host", username="user", sftp_client=client)
    assert storage.list() == ["job/a.tar", "job/sub/deep.bin", "job2/b.tar", "loose.txt"]
    assert storage.list("job") == ["job/a.tar", "job/sub/deep.bin"]
    assert storage.list("job/sub") == ["job/sub/deep.bin"]
    assert storage.list("missing") == []
    assert storage.list("loose.txt") == ["loose.txt"]


def test_sftp_transport_failures_are_not_missing_objects(tmp_path: Path) -> None:
    client = _Sftp(_SFTP_TREE)
    storage = SFTPStorage("host", username="user", sftp_client=client)
    assert storage.exists("loose.txt") is True
    assert storage.exists("nope") is False
    client.stat_error = OSError(errno.ECONNRESET, "reset")
    with pytest.raises(GofileError) as stat_failed:
        storage.exists("loose.txt")
    assert stat_failed.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError) as list_failed:
        storage.list("job")
    assert list_failed.value.code == "NETWORK_ERROR"
    client.stat_error = RuntimeError("channel closed")
    with pytest.raises(GofileError) as channel:
        storage.exists("loose.txt")
    assert channel.value.code == "NETWORK_ERROR"
    client.stat_error = None
    client.list_error = OSError(errno.ECONNRESET, "reset")
    with pytest.raises(GofileError) as listing:
        storage.list()
    assert listing.value.code == "NETWORK_ERROR"
    client.list_error = None
    # An unverified host is a policy failure, not a missing object.
    with pytest.raises(GofileError) as policy:
        SFTPStorage("host", username="user").exists("loose.txt")
    assert policy.value.code == "AUTH_REQUIRED"

    source = tmp_path / "src.bin"
    source.write_bytes(b"x")
    link = tmp_path / "src-link.bin"
    link.symlink_to(source)
    with pytest.raises(GofileError) as symlinked:
        storage.upload(link, "k")
    assert symlinked.value.code == "INVALID_INPUT"


def test_sftp_download_is_symlink_safe(tmp_path: Path) -> None:
    client = _Sftp(_SFTP_TREE)
    storage = SFTPStorage("host", username="user", sftp_client=client)
    source = tmp_path / "src.bin"
    source.write_bytes(b"payload")
    storage.upload(source, "obj.bin")
    out = tmp_path / "out.bin"
    assert storage.download("obj.bin", out)["ok"] is True
    assert out.read_bytes() == b"payload"
    assert [item.name for item in tmp_path.iterdir()] == ["out.bin", "src.bin"]

    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"original")
    link = tmp_path / "link.bin"
    link.symlink_to(victim)
    with pytest.raises(GofileError) as caught:
        storage.download("obj.bin", link)
    assert caught.value.code == "UNSAFE_PATH"
    assert victim.read_bytes() == b"original"

    # A client that leaves a directory where the temporary belongs is refused.
    client.get_makes_directory = True
    with pytest.raises(GofileError) as irregular:
        storage.download("obj.bin", tmp_path / "again.bin")
    assert irregular.value.code == "UNSAFE_PATH"
    assert not (tmp_path / "again.bin").exists()
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "link.bin",
        "out.bin",
        "src.bin",
        "victim.txt",
    ]


def test_sftp_transport_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    injected = _Sftp({})
    storage = SFTPStorage("host", username="user", sftp_client=injected)
    storage.close()
    assert storage._sftp is injected  # caller-owned clients are left alone

    transports: list[Any] = []

    class Transport:
        def __init__(self, address: Any) -> None:
            self.closed = False
            transports.append(self)

        def connect(self, **kwargs: Any) -> None:
            if kwargs.get("username") == "boom":
                raise RuntimeError("handshake failed")

        def close(self) -> None:
            self.closed = True

    class SFTPClient:
        @staticmethod
        def from_transport(transport: Any) -> str:
            return f"client-{len(transports)}"

    monkeypatch.setitem(
        sys.modules,
        "paramiko",
        types.SimpleNamespace(Transport=Transport, SFTPClient=SFTPClient),  # type: ignore[arg-type]
    )
    owned = SFTPStorage("host", username="user", allow_unknown_host=True)
    assert owned._client() == "client-1"
    owned.close()
    assert transports[0].closed is True and owned._sftp is None
    owned.close()  # idempotent
    with pytest.raises(RuntimeError, match="handshake failed"):
        SFTPStorage("host", username="boom", allow_unknown_host=True)._client()
    assert transports[1].closed is True


# --------------------------------------------------------------------------------------
# S3
# --------------------------------------------------------------------------------------


class _ClientError(Exception):
    def __init__(self, code: Any = "", status: Any = None, shape: str = "ok") -> None:
        super().__init__(code)
        if shape == "ok":
            self.response: Any = {
                "Error": {"Code": code},
                "ResponseMetadata": {"HTTPStatusCode": status},
            }
        elif shape == "text-error":
            self.response = {"Error": "AccessDenied", "ResponseMetadata": ["x"]}
        else:
            self.response = "not a mapping"


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._done = False

    def read(self, size: int = -1) -> bytes:
        if self._done:
            return b""
        self._done = True
        return self._data


class _ClosableBody(_Body):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _S3:
    def __init__(self, keys: dict[str, bytes]) -> None:
        self.objects = dict(keys)
        self.get_error: Optional[Exception] = None
        self.head_error: Optional[Exception] = None
        self.upload_file_error: Optional[Exception] = None
        self.uploaded: list[tuple[str, str, str]] = []
        self.put_bodies: list[Any] = []
        self.closable_body = True

    def put_object(self, Bucket: str, Key: str, Body: Any) -> None:
        self.put_bodies.append(Body)
        self.objects[Key] = Body.read() if hasattr(Body, "read") else Body

    def upload_file(self, local: str, bucket: str, key: str) -> None:
        if self.upload_file_error is not None:
            raise self.upload_file_error
        self.uploaded.append((local, bucket, key))
        self.objects[key] = Path(local).read_bytes()

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if self.get_error is not None:
            raise self.get_error
        if Key not in self.objects:
            raise _ClientError("NoSuchKey", 404)
        body = _ClosableBody(self.objects[Key]) if self.closable_body else _Body(self.objects[Key])
        return {"Body": body}

    def head_object(self, Bucket: str, Key: str) -> None:
        if self.head_error is not None:
            raise self.head_error
        if Key not in self.objects:
            raise _ClientError("404", 404)

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        prefix = kwargs["Prefix"]
        keys = sorted(key for key in self.objects if key.startswith(prefix))
        return {"Contents": [{"Key": key} for key in keys], "IsTruncated": False}

    def delete_object(self, Bucket: str, Key: str) -> None:
        self.objects.pop(Key, None)


def test_s3_list_respects_prefix_boundaries_and_skips_placeholders() -> None:
    client = _S3(
        {
            "p/nightly/20260101T000000Z.tar.gz": b"1",
            "p/nightly/20260102T000000Z.tar.gz": b"2",
            "p/nightly/sub/deep.bin": b"3",
            "p/nightly/": b"",
            "p/nightly2/20260103T000000Z.tar.gz": b"other job",
            "p/nightly-old/x": b"4",
        }
    )
    storage = S3Storage("bucket", prefix="p", client=client)
    # `nightly` must not match `nightly2` or `nightly-old`; placeholders are not objects.
    assert storage.list("nightly") == [
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260102T000000Z.tar.gz",
        "nightly/sub/deep.bin",
    ]
    assert storage.list() == [
        "nightly-old/x",
        "nightly/20260101T000000Z.tar.gz",
        "nightly/20260102T000000Z.tar.gz",
        "nightly/sub/deep.bin",
        "nightly2/20260103T000000Z.tar.gz",
    ]
    assert storage.list("nightly/20260101T000000Z.tar.gz") == ["nightly/20260101T000000Z.tar.gz"]
    assert storage.list("missing") == []
    job = BackupJob("nightly", Path("."), "folder", retention=1)
    assert _prune_storage(storage, job) == ["nightly/20260101T000000Z.tar.gz"]
    assert "p/nightly2/20260103T000000Z.tar.gz" in client.objects


def test_s3_error_mapping_never_assumes_not_found() -> None:
    assert _s3_error(RuntimeError("no response"), "object x").code == "NETWORK_ERROR"
    assert _s3_error(RuntimeError("no response"), "object x").retryable is True
    assert _s3_error(_ClientError("NoSuchKey", None), "object x").code == "NOT_FOUND"
    assert _s3_error(_ClientError("", 404), "object x").code == "NOT_FOUND"
    assert _s3_error(_ClientError("", 410), "object x").code == "NOT_FOUND"
    assert _s3_error(_ClientError("AccessDenied", None), "object x").code == "ACCESS_DENIED"
    assert _s3_error(_ClientError("", 403), "object x").code == "ACCESS_DENIED"
    throttled = _s3_error(_ClientError("", 429), "object x")
    assert (throttled.code, throttled.retryable) == ("RATE_LIMIT", True)
    assert _s3_error(_ClientError("SlowDown", 503), "object x").code == "RATE_LIMIT"
    server = _s3_error(_ClientError("", 500), "object x")
    assert (server.code, server.retryable, server.http_status) == ("NETWORK_ERROR", True, 500)
    client = _s3_error(_ClientError("", 400), "object x")
    assert (client.code, client.retryable) == ("NETWORK_ERROR", False)
    unknown = _s3_error(_ClientError("Weird", None), "object x")
    assert (unknown.code, unknown.retryable, unknown.http_status) == ("NETWORK_ERROR", True, None)
    # Malformed response shapes degrade to a retryable network error.
    assert _s3_error(_ClientError(shape="text-error"), "object x").code == "NETWORK_ERROR"
    assert _s3_error(_ClientError(shape="scalar"), "object x").code == "NETWORK_ERROR"


def test_s3_operations_map_errors_and_stream_uploads(tmp_path: Path) -> None:
    client = _S3({"obj.bin": b"payload"})
    storage = S3Storage("bucket", client=client)
    source = tmp_path / "src.bin"
    source.write_bytes(b"payload")
    out = tmp_path / "out.bin"

    # `upload_file` is preferred: it streams and uses multipart for large objects.
    storage.upload(source, "obj.bin")
    assert client.uploaded == [(str(source), "bucket", "obj.bin")]
    client.upload_file_error = OSError("connection reset")
    with pytest.raises(GofileError) as upload_failed:
        storage.upload(source, "obj.bin")
    assert upload_failed.value.code == "NETWORK_ERROR"
    client.upload_file_error = None

    # Minimal clients without `upload_file` get a streamed descriptor, not a buffer.
    class _Minimal:
        def __init__(self) -> None:
            self.body: Any = None

        def put_object(self, Bucket: str, Key: str, Body: Any) -> None:
            self.body = Body

    minimal = _Minimal()
    S3Storage("bucket", client=minimal).upload(source, "obj.bin")
    assert hasattr(minimal.body, "read")

    client.get_error = _ClientError("AccessDenied", 403)
    with pytest.raises(GofileError) as denied:
        storage.download("obj.bin", out)
    assert denied.value.code == "ACCESS_DENIED"
    client.get_error = RuntimeError("endpoint down")
    with pytest.raises(GofileError) as down:
        storage.download("obj.bin", out)
    assert down.value.code == "NETWORK_ERROR"
    marker = GofileError("AUTH_REQUIRED", "sentinel")
    client.get_error = marker
    with pytest.raises(GofileError) as passthrough:
        storage.download("obj.bin", out)
    assert passthrough.value is marker
    client.get_error = None
    assert storage.download("obj.bin", out)["ok"] is True
    assert out.read_bytes() == b"payload"
    # Bodies that cannot be closed are still downloaded.
    client.closable_body = False
    assert storage.download("obj.bin", tmp_path / "out2.bin")["ok"] is True
    client.closable_body = True

    assert storage.exists("obj.bin") is True
    assert storage.exists("missing") is False
    client.head_error = _ClientError("", 403)
    with pytest.raises(GofileError) as head_denied:
        storage.exists("obj.bin")
    assert head_denied.value.code == "ACCESS_DENIED"
    client.head_error = _ClientError("", 500)
    with pytest.raises(GofileError) as head_failed:
        storage.exists("obj.bin")
    assert head_failed.value.code == "NETWORK_ERROR"
    client.head_error = marker
    with pytest.raises(GofileError) as head_marker:
        storage.exists("obj.bin")
    assert head_marker.value is marker
    client.head_error = None

    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"original")
    link = tmp_path / "link.bin"
    link.symlink_to(victim)
    with pytest.raises(GofileError) as unsafe:
        storage.download("obj.bin", link)
    assert unsafe.value.code == "UNSAFE_PATH"
    assert victim.read_bytes() == b"original"
    link_src = tmp_path / "src-link.bin"
    link_src.symlink_to(source)
    with pytest.raises(GofileError) as symlinked:
        storage.upload(link_src, "obj.bin")
    assert symlinked.value.code == "INVALID_INPUT"


# --------------------------------------------------------------------------------------
# backup_spec: retention deletes only this job's archives, and plugins are closed
# --------------------------------------------------------------------------------------


def test_storage_backup_keys_are_strictly_this_jobs_archives() -> None:
    job = BackupJob("nightly", Path("."), "folder")
    assert _is_storage_backup(job, "nightly/20260101T000000Z.tar.gz") is True
    assert _is_storage_backup(job, "nightly/20260101T000000Z-2.tar.gz") is True
    for foreign in (
        "nightly",
        "nightly/notes.txt",
        "nightly/20260101T000000Z.tar.gz.gftidx.json",
        "nightly/20260101T000000Z.zip",
        "nightly2/20260101T000000Z.tar.gz",
        "other/nightly/20260101T000000Z.tar.gz",
        "nightly/sub/20260101T000000Z.tar.gz",
        "nightly/2026.tar.gz",
    ):
        assert _is_storage_backup(job, foreign) is False
    assert _storage_backup_keys(job, ["nightly", "nightly/20260101T000000Z.tar.gz"]) == [
        "nightly/20260101T000000Z.tar.gz"
    ]


class _ClosingStorage(LocalStorage):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def test_storage_backup_and_drill_prune_only_archives_and_close_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_bytes(b"alpha")
    store = tmp_path / "store"
    storage = _ClosingStorage(store)
    monkeypatch.setattr(backup_spec, "_open_storage", lambda job: storage)
    options = {"root": str(store)}
    keep_all = BackupJob("nightly", source, "folder", storage="local", storage_options=options)
    keys = [_run_storage_backup(keep_all)["key"] for _ in range(3)]
    assert keys[0].endswith(".tar.gz") and keys[1].endswith("-1.tar.gz")
    assert keys[2].endswith("-2.tar.gz")
    assert sorted(item.name for item in (store / "nightly").iterdir()) == sorted(
        key.split("/")[-1] for key in keys
    )
    assert storage.closed == 3

    # Unrelated objects under the prefix and a sibling job are never pruned.
    (store / "nightly" / "notes.txt").write_bytes(b"keep")
    (store / "nightly2").mkdir()
    (store / "nightly2" / "20260101T000000Z.tar.gz").write_bytes(b"keep")
    job = BackupJob(
        "nightly", source, "folder", retention=1, storage="local", storage_options=options
    )
    keys.append(_run_storage_backup(job)["key"])
    assert keys[3].endswith("-3.tar.gz")
    # Retention kept only the newest archive.
    assert sorted(item.name for item in (store / "nightly").iterdir()) == sorted(
        ["notes.txt", keys[3].split("/")[-1]]
    )
    assert (store / "nightly" / "notes.txt").is_file()
    assert (store / "nightly2" / "20260101T000000Z.tar.gz").is_file()
    assert storage.closed == 4

    drill = run_restore_drill(object(), job, tmp_path / "drill")
    assert drill["ok"] is True and drill["restored_files"] == 1
    assert drill["restore"]["key"] == keys[3]
    assert storage.closed == 5

    class _NoClose:
        pass

    _close_storage(_NoClose())
    _close_storage(storage)
    assert storage.closed == 6


def test_open_storage_rejects_unknown_plugin_options(tmp_path: Path) -> None:
    cases = [
        ("s3", {"bucket": "b", "prefixh": "x"}),
        ("webdav", {"base_url": "https://example.test", "usernme": "u"}),
        ("sftp", {"host": "h", "username": "u", "portt": 22}),
    ]
    for storage, options in cases:
        with pytest.raises(GofileError) as caught:
            backup_spec._open_storage(
                BackupJob("j", tmp_path, "f", storage=storage, storage_options=options)
            )
        assert caught.value.code == "INVALID_INPUT"
        assert "Unknown" in str(caught.value)
    # Known options still reach the plugin.
    plugin = backup_spec._open_storage(
        BackupJob(
            "j",
            tmp_path,
            "f",
            storage="s3",
            storage_options={"bucket": "b", "prefix": "p", "client": types.SimpleNamespace()},
        )
    )
    assert plugin.bucket == "b" and plugin.prefix == "p"


def test_job_spec_cannot_inject_transport_objects(tmp_path: Path) -> None:
    base = {"name": "j", "source": str(tmp_path), "folder_id": "f", "storage": "s3"}
    for key in ("client", "session", "sftp_client"):
        with pytest.raises(GofileError) as caught:
            backup_spec.parse_job_spec(
                {**base, "storage_options": {"bucket": "b", key: {}}}, base_dir=tmp_path
            )
        assert caught.value.code == "INVALID_INPUT" and key in str(caught.value)
    job = backup_spec.parse_job_spec(
        {**base, "storage_options": {"bucket": "b"}}, base_dir=tmp_path
    )
    assert job.storage_options == {"bucket": "b"}


def test_plugin_registry_registers_each_plugin_once() -> None:
    import threading

    from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest, PluginRegistry

    registry = PluginRegistry()
    manifest = PluginManifest(
        name="demo",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        kind="storage",
        factory=lambda **kwargs: kwargs,
    )
    barrier = threading.Barrier(8)
    results: list[str] = []
    results_lock = threading.Lock()

    def register() -> None:
        barrier.wait()
        try:
            registry.register(manifest)
            outcome = "ok"
        except GofileError as error:
            outcome = error.code
        with results_lock:
            results.append(outcome)

    threads = [threading.Thread(target=register) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["COLLISION"] * 7 + ["ok"]
    assert registry.create("storage", "demo", bucket="b") == {"bucket": "b"}
    assert [item.name for item in registry.manifests("storage")] == ["demo"]
