"""S3 storage backend against a fake boto3 client."""

from __future__ import annotations

import builtins
import io
import sys
import types
from pathlib import Path
from typing import Any, Optional

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs.backup_spec import BackupJob, _prune_storage
from gofile_tool.storage.base import sha256_file
from gofile_tool.storage.s3 import S3Storage, _s3_error


class _Body(io.BytesIO):
    pass


class _ClientError(Exception):
    """Minimal botocore `ClientError` shape."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class _S3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_head = False

    def put_object(self, Bucket: str, Key: str, Body: Any) -> None:
        self.objects[Key] = Body.read() if hasattr(Body, "read") else Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise _ClientError("NoSuchKey", 404)
        return {"Body": _Body(self.objects[Key])}

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        prefix = kwargs["Prefix"]
        keys = sorted(key for key in self.objects if key.startswith(prefix))
        if "ContinuationToken" not in kwargs:
            page, token = keys[:1], ("next" if len(keys) > 1 else None)
        else:
            page, token = keys[1:], None
        return {
            "Contents": [{"Key": key} for key in page],
            "IsTruncated": token is not None,
            "NextContinuationToken": token,
        }

    def delete_object(self, Bucket: str, Key: str) -> None:
        self.objects.pop(Key, None)

    def head_object(self, Bucket: str, Key: str) -> None:
        if Key not in self.objects:
            raise _ClientError("404", 404)


def test_s3_storage_with_fake_client(tmp_path: Path) -> None:
    client = _S3Client()
    storage = S3Storage("bucket", prefix="prefix", client=client)
    src = tmp_path / "src"
    src.write_bytes(b"abcdef")
    result = storage.upload(src, "dir/a")
    assert result["key"] == "prefix/dir/a"
    assert client.objects["prefix/dir/a"] == b"abcdef"
    out = tmp_path / "out"
    assert storage.download("dir/a", out)["sha256"] == sha256_file(out)
    assert out.read_bytes() == b"abcdef"
    storage.upload(src, "dir/b")
    storage.upload(src, "dir2/c")
    # Recursive, full keys, paginated; `dir` must not match `dir2`.
    assert storage.list() == ["dir/a", "dir/b", "dir2/c"]
    assert storage.list("dir") == ["dir/a", "dir/b"]
    assert storage.list("dir2") == ["dir2/c"]
    assert storage.list("missing") == []
    assert storage.exists("dir/a")
    storage.delete("dir/a")
    assert not storage.exists("dir/a")
    with pytest.raises(GofileError) as missing:
        storage.download("missing", out)
    assert missing.value.code == "NOT_FOUND"
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    with pytest.raises(GofileError):
        S3Storage("")


def test_s3_gofile_error_passthrough() -> None:
    marker = GofileError("AUTH_REQUIRED", "sentinel")

    class Client:
        def get_object(self, **kwargs: Any) -> Any:
            raise marker

    storage = S3Storage("bucket", client=Client())
    with pytest.raises(GofileError) as caught:
        storage.download("key", Path("/tmp/unused"))
    assert caught.value is marker


def test_s3_import_fallback_and_pagination_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "boto3":
            raise ImportError("boto3")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(GofileError):
        S3Storage("bucket")
    monkeypatch.setattr(builtins, "__import__", real_import)
    fake_boto = types.SimpleNamespace(client=lambda service, region_name=None: object())
    monkeypatch.setitem(sys.modules, "boto3", fake_boto)  # type: ignore[arg-type]
    assert S3Storage("bucket", region="x").client is not None

    class Client:
        def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
            return {"Contents": [{"Key": "loose"}], "IsTruncated": True}

    assert S3Storage("bucket", client=Client()).list() == ["loose"]


class _S3ClientError(Exception):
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


class _S3Body:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._done = False

    def read(self, size: int = -1) -> bytes:
        if self._done:
            return b""
        self._done = True
        return self._data


class _ClosableBody(_S3Body):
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
            raise _S3ClientError("NoSuchKey", 404)
        body = (
            _ClosableBody(self.objects[Key]) if self.closable_body else _S3Body(self.objects[Key])
        )
        return {"Body": body}

    def head_object(self, Bucket: str, Key: str) -> None:
        if self.head_error is not None:
            raise self.head_error
        if Key not in self.objects:
            raise _S3ClientError("404", 404)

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
    assert _s3_error(_S3ClientError("NoSuchKey", None), "object x").code == "NOT_FOUND"
    assert _s3_error(_S3ClientError("", 404), "object x").code == "NOT_FOUND"
    assert _s3_error(_S3ClientError("", 410), "object x").code == "NOT_FOUND"
    assert _s3_error(_S3ClientError("AccessDenied", None), "object x").code == "ACCESS_DENIED"
    assert _s3_error(_S3ClientError("", 403), "object x").code == "ACCESS_DENIED"
    throttled = _s3_error(_S3ClientError("", 429), "object x")
    assert (throttled.code, throttled.retryable) == ("RATE_LIMIT", True)
    assert _s3_error(_S3ClientError("SlowDown", 503), "object x").code == "RATE_LIMIT"
    server = _s3_error(_S3ClientError("", 500), "object x")
    assert (server.code, server.retryable, server.http_status) == ("NETWORK_ERROR", True, 500)
    client = _s3_error(_S3ClientError("", 400), "object x")
    assert (client.code, client.retryable) == ("NETWORK_ERROR", False)
    unknown = _s3_error(_S3ClientError("Weird", None), "object x")
    assert (unknown.code, unknown.retryable, unknown.http_status) == ("NETWORK_ERROR", True, None)
    # Malformed response shapes degrade to a retryable network error.
    assert _s3_error(_S3ClientError(shape="text-error"), "object x").code == "NETWORK_ERROR"
    assert _s3_error(_S3ClientError(shape="scalar"), "object x").code == "NETWORK_ERROR"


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

    client.get_error = _S3ClientError("AccessDenied", 403)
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
    client.head_error = _S3ClientError("", 403)
    with pytest.raises(GofileError) as head_denied:
        storage.exists("obj.bin")
    assert head_denied.value.code == "ACCESS_DENIED"
    client.head_error = _S3ClientError("", 500)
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
