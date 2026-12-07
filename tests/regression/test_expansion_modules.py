"""Unit coverage for the 0.4.0 expansion modules."""

from __future__ import annotations

import errno
import io
import json
import os
import stat
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from gofile_tool.controlplane import ROLES, AuditLog, ControlPlane
from gofile_tool.errors import GofileError
from gofile_tool.hardening import (
    ExtractionBudget,
    clean_member_path,
    extract_regular_file,
    safe_permissions,
)
from gofile_tool.integrations.mcp.scopes import (
    SCOPE_FOR_TOOL,
    SCOPES,
    ScopePolicy,
    policy_from_legacy,
)
from gofile_tool.jobs.backup_spec import (
    BackupJob,
    _optional_str,
    _toml_loads,
    load_job_spec,
    parse_job_spec,
    run_backup_job,
    run_restore_drill,
)
from gofile_tool.jobs.scheduler import Scheduler, load_scheduled_jobs, parse_interval
from gofile_tool.observability import JsonEventLogger, Metrics, Timer, health_snapshot
from gofile_tool.plugins.sdk import (
    PLUGIN_API_VERSION,
    PluginManifest,
    PluginRegistry,
    is_compatible,
    parse_semver,
)
from gofile_tool.storage.base import StoragePlugin, atomic_publish, clean_key, sha256_file
from gofile_tool.storage.local import LocalStorage
from gofile_tool.storage.s3 import S3Storage
from gofile_tool.storage.sftp import SFTPStorage
from gofile_tool.storage.webdav import WebDAVStorage
from gofile_tool.transfers import envelope
from gofile_tool.webui import WebUIState, create_app


def test_storage_base_validation_and_atomic_publish(tmp_path: Path) -> None:
    assert clean_key("a/b/c.txt") == "a/b/c.txt"
    assert clean_key("a\\b") == "a/b"
    assert clean_key("./a//b") == "a/b"
    for key in ("", "/abs", "..\\evil", "a/../../b", "bad\x00key"):
        with pytest.raises(GofileError):
            clean_key(key)
    with pytest.raises(GofileError):
        clean_key("/")
    first = tmp_path / "a"
    first.write_text("a")
    digest = sha256_file(first)
    assert len(digest) == 64
    dst = tmp_path / "dest"
    tmp = tmp_path / "tmp"
    tmp.write_text("payload")
    atomic_publish(tmp, dst)
    assert dst.read_text() == "payload"
    tmp.write_text("new")
    atomic_publish(tmp, dst, overwrite=True)
    assert dst.read_text() == "new"
    tmp.write_text("again")
    with pytest.raises(GofileError):
        atomic_publish(tmp, dst)
    tmp.unlink()
    link = tmp_path / "link"
    link.symlink_to(first)
    tmp.write_text("x")
    with pytest.raises(GofileError):
        atomic_publish(tmp, link)
    assert tmp.exists()


def test_local_storage_roundtrip_and_protections(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    assert isinstance(storage, StoragePlugin)
    src = tmp_path / "src"
    src.write_bytes(b"data" * 10)
    result = storage.upload(src, "dir/file.bin")
    assert result["ok"] and result["size"] == 40
    assert storage.exists("dir/file.bin")
    assert storage.list() == ["dir/file.bin"]
    assert storage.list("dir/file.bin") == ["dir/file.bin"]
    assert storage.list("missing") == []
    out = tmp_path / "out"
    assert storage.download("dir/file.bin", out)["sha256"] == sha256_file(out)
    assert out.read_bytes() == src.read_bytes()
    with pytest.raises(GofileError):
        storage.upload(src, "../escape")
    with pytest.raises(GofileError):
        storage.download("missing", tmp_path / "x")
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    with pytest.raises(GofileError):
        storage.upload(tmp_path, "x")
    nested = storage.root / "nested"
    nested.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (nested / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(GofileError):
        storage.upload(src, "nested/link/object")
    assert not storage.exists("nested/link/object")
    storage.delete("dir/file.bin")
    assert not storage.exists("dir/file.bin")
    storage.delete("dir/file.bin")
    directory_key = "adir"
    (storage.root / directory_key).mkdir()
    with pytest.raises(GofileError):
        storage.delete(directory_key)
    link_file = storage.root / "linkfile"
    link_file.symlink_to(src)
    assert storage.list() == []
    with pytest.raises(GofileError):
        storage.download("linkfile", tmp_path / "x")
    assert not storage.exists("linkfile")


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


class _SFTPClient:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, local: str, remote: str) -> None:
        self.files[remote] = Path(local).read_bytes()

    def get(self, remote: str, local: str) -> None:
        if remote not in self.files:
            raise FileNotFoundError(errno.ENOENT, remote)
        Path(local).write_bytes(self.files[remote])

    def listdir_attr(self, prefix: str) -> list[Any]:
        if prefix != "." and prefix not in self.files:
            raise FileNotFoundError(errno.ENOENT, prefix)
        return [type("Attr", (), {"filename": "a"})(), type("Attr", (), {"filename": "b"})()]

    def remove(self, key: str) -> None:
        self.files.pop(key, None)

    def stat(self, key: str) -> None:
        if key not in self.files:
            raise FileNotFoundError(errno.ENOENT, key)


def test_sftp_storage_with_fake_client(tmp_path: Path) -> None:
    client = _SFTPClient()
    storage = SFTPStorage("host", username="user", sftp_client=client)
    src = tmp_path / "f"
    src.write_bytes(b"sftp")
    storage.upload(src, "f")
    out = tmp_path / "out"
    storage.download("f", out)
    assert out.read_bytes() == b"sftp"
    assert storage.list() == ["a", "b"]
    # A missing prefix lists as empty; a prefix naming one object lists that key.
    assert storage.list("prefix") == []
    storage.upload(src, "prefix")
    assert storage.list("prefix") == ["prefix/a", "prefix/b"]
    assert storage.exists("f")
    assert not storage.exists("missing")
    storage.delete("f")
    assert not storage.exists("f")
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    with pytest.raises(GofileError):
        SFTPStorage("", username="")
    with pytest.raises(GofileError):
        SFTPStorage("host", username="user")._client()


def test_plugin_sdk_and_registry() -> None:
    assert PLUGIN_API_VERSION
    assert parse_semver("1.2.3") == (1, 2, 3)
    with pytest.raises(GofileError):
        parse_semver("v1")
    assert is_compatible("1.0.0")
    assert not is_compatible("2.0.0")
    assert not is_compatible("1.99.0")
    manifest = PluginManifest("x", "1.0.0", "1.0.0", "storage", lambda **kwargs: kwargs)
    registry = PluginRegistry()
    registry.register(manifest)
    assert registry.create("storage", "x", key=1) == {"key": 1}
    assert registry.manifests() == [manifest]
    assert registry.manifests("other") == []
    with pytest.raises(GofileError):
        registry.register(manifest)
    registry.register(manifest, replace=True)
    with pytest.raises(GofileError):
        registry.create("storage", "missing")
    for bad in (
        PluginManifest("", "1.0.0", "1.0.0", "storage", lambda: None),
        PluginManifest("x", "v1", "1.0.0", "storage", lambda: None),
        PluginManifest("x", "1.0.0", "nope", "storage", lambda: None),
    ):
        with pytest.raises(GofileError):
            registry.register(bad)
    incompatible = PluginManifest("new", "1.0.0", "2.0.0", "storage", lambda: None)
    with pytest.raises(GofileError):
        registry.register(incompatible)
    assert registry.discover("gofile_tool.no_such_group") == 0


def test_backup_job_spec_json_toml_and_validation(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    spec = {
        "name": "nightly",
        "source": "source",
        "folder_id": "abc",
        "compression": "zst",
        "include": "*.txt",
        "exclude": "tmp",
        "min_size": 1,
        "max_size": 100,
        "max_files": 10,
        "retention": 3,
        "verify": True,
        "storage": "local",
        "storage_options": {"root": "x"},
        "schedule": "1h",
    }
    json_path = tmp_path / "job.json"
    json_path.write_text(json.dumps(spec))
    job = load_job_spec(json_path)
    assert job.name == "nightly" and job.source == source.resolve()
    toml_path = tmp_path / "job.toml"
    toml_path.write_text('name="t"\nsource="."\nfolder_id="f"\n')
    assert load_job_spec(toml_path).name == "t"
    assert _optional_str(None, "x") is None
    with pytest.raises(GofileError):
        _optional_str(3, "x")
    with pytest.raises(GofileError):
        load_job_spec(tmp_path / "missing")
    bad = tmp_path / "job.bad"
    bad.write_text("{}")
    with pytest.raises(GofileError):
        load_job_spec(bad)
    malformed = tmp_path / "bad.json"
    malformed.write_text("{")
    with pytest.raises(GofileError):
        load_job_spec(malformed)
    array = tmp_path / "array.json"
    array.write_text("[]")
    with pytest.raises(GofileError):
        load_job_spec(array)
    symlink = tmp_path / "link.json"
    symlink.symlink_to(json_path)
    with pytest.raises(GofileError):
        load_job_spec(symlink)
    unknown = dict(spec, extra=1)
    with pytest.raises(GofileError):
        parse_job_spec(unknown, base_dir=tmp_path)
    for field, value in (
        ("name", ""),
        ("source", ""),
        ("folder_id", ""),
        ("compression", "rar"),
        ("retention", -1),
        ("max_files", 0),
        ("min_size", -1),
        ("max_size", -1),
        ("max_size", 0),
        ("verify", "yes"),
        ("storage_options", []),
        ("schedule", ""),
    ):
        candidate = dict(spec)
        candidate[field] = value
        if field == "max_size":
            candidate["min_size"] = 10
        with pytest.raises(GofileError):
            parse_job_spec(candidate, base_dir=tmp_path)
    absolute = dict(spec, source=str(source))
    assert parse_job_spec(absolute, base_dir=tmp_path).source == source
    assert _toml_loads('a="b"') == {"a": "b"}


def test_backup_and_restore_drill(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a").write_text("a")
    job = BackupJob("j", source, "folder", compression="none")
    calls: list[dict[str, Any]] = []
    import gofile_tool.transfers.archive as archive

    def fake_upload(client: Any, src: Path, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_upload", fake_upload)
    result = run_backup_job(object(), job)
    assert result["ok"] and calls[0]["with_index"] is True
    with pytest.raises(GofileError):
        run_backup_job(object(), BackupJob("j", tmp_path / "missing", "f"))

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "a").write_text("a")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "j.tar", "createTime": 1}]

    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill")
    assert drill["ok"] and drill["restored_files"] == 1

    def bad_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "a").write_text("different")
        (dest / "extra").write_text("x")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", bad_download)
    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill2")
    assert not drill["ok"] and drill["extra"] == ["extra"] and drill["mismatched"] == ["a"]

    def missing_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", missing_download)
    drill = run_restore_drill(DrillClient(), job, tmp_path / "drill3")
    assert drill["missing"] == ["a"]

    def symlink_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        dest.mkdir(parents=True)
        (dest / "link").symlink_to(source / "a")
        return {"ok": True}

    monkeypatch.setattr(archive, "archive_download", symlink_download)
    with pytest.raises(GofileError):
        run_restore_drill(DrillClient(), job, tmp_path / "drill4")


def test_scheduler_and_scheduled_job_loading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert parse_interval(5) == 5
    assert parse_interval("2m") == 120
    assert parse_interval("1h") == 3600
    assert parse_interval("1d") == 86400
    assert parse_interval("1s") == 1
    for value in (0, -1, True, "", "xh", "0m"):
        with pytest.raises(GofileError):
            parse_interval(value)
    now = [100.0]
    scheduler = Scheduler(clock=lambda: now[0])
    events: list[str] = []
    scheduler.add("a", 10, lambda: events.append("a") or {"ok": True})
    scheduler.add("b", 10, lambda: events.append("b"), run_immediately=False)
    with pytest.raises(GofileError):
        scheduler.add("a", 10, lambda: None)
    assert scheduler.run_pending()[0][0] == "a"
    now[0] += 10
    assert [name for name, _ in scheduler.run_pending()] == ["a", "b"]

    def broken() -> None:
        raise RuntimeError("boom")

    scheduler.add("broken", 1, broken)
    now[0] += 10
    results = scheduler.run_pending()
    assert any(isinstance(result, dict) and not result["ok"] for _, result in results)
    assert scheduler.jobs[2].last_error
    stop = threading.Event()
    stop.set()
    assert scheduler.run_forever(stop) == 0
    scheduler.run_forever(threading.Event(), max_iterations=1)
    with pytest.raises(GofileError):
        scheduler.run_forever(threading.Event(), poll_seconds=0, max_iterations=1)
    source = tmp_path / "source"
    source.mkdir()
    spec = tmp_path / "job.json"
    spec.write_text(
        json.dumps({"name": "n", "source": str(source), "folder_id": "f", "schedule": "1m"})
    )

    monkeypatch.setattr(
        "gofile_tool.jobs.backup_spec.run_backup_job", lambda client, job: {"ok": True}
    )
    loaded = load_scheduled_jobs(spec, object(), scheduler)
    assert loaded[0].name == "n"
    scheduler.run_pending()
    no_schedule = tmp_path / "nosched.json"
    no_schedule.write_text(json.dumps({"name": "n2", "source": str(source), "folder_id": "f"}))
    with pytest.raises(GofileError):
        load_scheduled_jobs(no_schedule, object(), scheduler)


def test_observability() -> None:
    metrics = Metrics()
    metrics.inc("requests")
    metrics.inc("requests", 2)
    metrics.gauge("workers", 4)
    metrics.observe("latency", 1.5)
    metrics.observe("latency", 2.5)
    with pytest.raises(ValueError):
        metrics.inc("requests", -1)
    snap = metrics.snapshot()
    assert snap["counters"]["requests"] == 3
    assert snap["gauges"]["workers"] == 4
    assert snap["observations"]["latency"]["max"] == 2.5
    text = metrics.to_prometheus()
    assert "requests 3" in text and "latency_count 2" in text
    empty = Metrics()
    assert empty.to_prometheus() == ""
    with Timer(metrics, "timer"):
        pass
    assert "timer" in metrics.snapshot()["observations"]
    stream = io.StringIO()
    logger = JsonEventLogger(stream)
    logger.emit("hello", value=1)
    assert logger.close() is None
    assert json.loads(stream.getvalue())["event"] == "hello"
    health = health_snapshot(metrics, extra={"version": "x"})
    assert health["ok"] and health["extra"]["version"] == "x"
    assert health_snapshot(metrics)["extra"] == {}


def test_metrics_write_json(tmp_path: Path) -> None:
    metrics = Metrics()
    metrics.inc("x")
    target = tmp_path / "metrics.json"
    metrics.write_json(target)
    assert json.loads(target.read_text())["counters"]["x"] == 1


def test_mcp_scopes_and_approval() -> None:
    assert "gofile:delete" in SCOPES
    assert SCOPE_FOR_TOOL["gofile_delete"] == "gofile:delete"
    policy = ScopePolicy({"gofile:read", "gofile:delete", "gofile:admin"})
    policy.authorize("gofile_stat")
    with pytest.raises(GofileError):
        policy.authorize("gofile_upload")
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete")
    grant = policy.issue_approval("gofile_delete")
    policy.authorize("gofile_delete", approval_token=grant["token"])
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token=grant["token"])
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token="bogus")
    short = ScopePolicy({"gofile:delete", "gofile:admin"}, approval_ttl_seconds=1)
    grant = short.issue_approval("gofile_delete")
    time.sleep(1.05)
    with pytest.raises(GofileError):
        short.authorize("gofile_delete", approval_token=grant["token"])
    short.issue_approval("gofile_delete", ttl_seconds=1)
    time.sleep(1.05)
    assert short.revoke_expired() == 1
    with pytest.raises(GofileError):
        short.issue_approval("gofile_delete", ttl_seconds=0)
    with pytest.raises(GofileError):
        short.issue_approval("gofile_delete", admin_scope="gofile:read")
    with pytest.raises(GofileError):
        short.scope_for("unknown")
    assert short.describe()["pending_approvals"] == 0
    with pytest.raises(GofileError):
        ScopePolicy({"bogus"})
    with pytest.raises(GofileError):
        ScopePolicy(set(), require_approval={"bogus"})
    with pytest.raises(GofileError):
        ScopePolicy(set(), approval_ttl_seconds=0)
    mismatched = ScopePolicy(
        {"gofile:delete", "gofile:admin", "gofile:read"}, require_approval={"gofile:delete"}
    )
    token = mismatched.issue_approval("gofile_delete")["token"]
    with pytest.raises(GofileError):
        ScopePolicy({"gofile:read", "gofile:delete"}).authorize(
            "gofile_delete", approval_token=token
        )
    legacy = policy_from_legacy(
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_pack=True,
        allow_repo=True,
        allow_resources=True,
        allow_upload=True,
        allow_delete=True,
        allow_admin=True,
    )
    assert legacy.granted == frozenset(SCOPES)
    empty = policy_from_legacy(allow_pack=False, allow_repo=False, allow_resources=False)
    assert empty.granted == frozenset()


def test_controlplane_rbac_and_audit(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    log = AuditLog(audit_path)
    assert log.verify() == {"ok": True, "records": 0, "head": "0" * 64}
    assert log.tail() == []
    with pytest.raises(GofileError):
        log.tail(0)
    log.append("alice", "one", detail=1)
    log.append("bob", "two")
    assert log.verify()["ok"] and log.verify()["records"] == 2
    assert len(log.tail(1)) == 1
    assert AuditLog(audit_path).verify()["ok"]
    original = audit_path.read_text()
    tampered = original.replace('"detail":1', '"detail":2')
    audit_path.write_text(tampered)
    assert not AuditLog(audit_path).verify()["ok"]
    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("{\n")
    with pytest.raises(GofileError):
        AuditLog(malformed).verify()
    log2 = AuditLog(tmp_path / "a.jsonl")
    log2.append("x", "y")
    text = (tmp_path / "a.jsonl").read_text()
    (tmp_path / "a.jsonl").write_text(
        text.replace('"prev":"' + "0" * 64 + '"', '"prev":"' + "1" * 64 + '"')
    )
    assert not log2.verify()["ok"]

    cp = ControlPlane(tmp_path / "cp.jsonl")
    with pytest.raises(GofileError):
        cp.add_principal("", "root")
    with pytest.raises(GofileError):
        cp.add_principal("alice", "root")
    credentials = {role: cp.add_principal(role, role) for role in ROLES}
    with pytest.raises(GofileError):
        cp.add_principal("viewer", "viewer")
    viewer = cp.authenticate(credentials["viewer"]["token"])
    assert cp.run(credentials["viewer"]["token"], "read:jobs", "jobs.list")["ok"]
    with pytest.raises(GofileError):
        cp.run(credentials["viewer"]["token"], "run:backup", "backup.run")
    assert cp.run(credentials["operator"]["token"], "run:backup", "backup.run")["ok"]
    assert cp.run(credentials["admin"]["token"], "manage:users", "users.create")["ok"]
    with pytest.raises(GofileError):
        cp.authenticate("bad")
    assert viewer.role == "viewer"
    assert cp.audit.verify()["ok"]


def test_envelope_multicast_roundtrip_and_errors(tmp_path: Path) -> None:
    from gofile_tool.transfers.crypto import generate_x25519_keypair

    keypair = generate_x25519_keypair()
    source = tmp_path / "plain"
    source.write_bytes(os.urandom(2 * (1 << 20) + 17))
    encrypted = tmp_path / "encrypted"
    stats = envelope.encrypt_file(
        source,
        encrypted,
        passphrases=["one", "two"],
        recipient_pubkeys=[keypair["public_key"]],
    )
    assert stats["recipients"] == 3
    info = envelope.inspect_envelope(encrypted)
    assert info["recipient_count"] == 3 and info["recipient_types"] == ["passphrase", "x25519"]
    for index, kwargs in enumerate(
        (
            {"passphrase": "one"},
            {"passphrase": "two"},
            {"private_key": keypair["private_key"]},
        )
    ):
        out = tmp_path / f"out{index}"
        assert envelope.decrypt_file(encrypted, out, **kwargs)["ok"]
        assert out.read_bytes() == source.read_bytes()
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, encrypted, passphrases=["x"])
    (tmp_path / "exists").write_bytes(b"")
    with pytest.raises(GofileError):
        envelope.decrypt_file(encrypted, tmp_path / "exists", passphrase="one")
    bad_output = tmp_path / "bad"
    with pytest.raises(GofileError):
        envelope.decrypt_file(encrypted, bad_output, passphrase="bad")
    assert not bad_output.exists()
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "no-recipient")
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "bad-kdf", passphrases=["x"], kdf="scrypt")
    with pytest.raises(GofileError):
        envelope.encrypt_file(
            source, tmp_path / "bad-pub", passphrases=["x"], recipient_pubkeys=["zz"]
        )
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, tmp_path / "short-pub", recipient_pubkeys=["00"])
    info_pbkdf = tmp_path / "pbkdf2"
    envelope.encrypt_file(source, info_pbkdf, passphrases=["x"], kdf="pbkdf2")
    assert envelope.decrypt_file(info_pbkdf, tmp_path / "pbkdf2-out", passphrase="x")["ok"]


def test_envelope_header_and_stream_errors(tmp_path: Path) -> None:
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b""), io.BytesIO(), passphrases=[])
    header, key = envelope.build_header(passphrases=["x"])
    assert len(key) == 32 and header["recipients"]
    raw = envelope._header_bytes(header)
    assert isinstance(raw, bytes)
    assert envelope._nonce(b"12345678", 1)
    out = io.BytesIO()
    stats = envelope.encrypt_stream(io.BytesIO(b"hello"), out, passphrases=["x"])
    assert stats["plaintext_bytes"] == 5
    plain = io.BytesIO()
    assert envelope.decrypt_stream(io.BytesIO(out.getvalue()), plain, passphrase="x")["ok"]
    assert plain.getvalue() == b"hello"
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(b"BAD"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\xff\xff\xff\xff"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00\x00\x00\x02{}"))
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(envelope.MAGIC_V3 + b"\x00\x00\x00\x02{}" + b"12345678"))
    bad_header = b'{"version": 3}'
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3 + len(bad_header).to_bytes(4, "big") + bad_header + b"12345678"
            )
        )
    empty_recipients = b'{"version": 3, "recipients": []}'
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3
                + len(empty_recipients).to_bytes(4, "big")
                + empty_recipients
                + b"12345678"
            )
        )
    malformed_json = b"{"
    with pytest.raises(GofileError):
        envelope.read_header(
            io.BytesIO(
                envelope.MAGIC_V3
                + len(malformed_json).to_bytes(4, "big")
                + malformed_json
                + b"12345678"
            )
        )
    # Valid header then truncation/no final frame.
    header, key = envelope.build_header(passphrases=["x"])
    header_raw = envelope._header_bytes(header)
    prefix = envelope.MAGIC_V3 + len(header_raw).to_bytes(4, "big") + header_raw + b"12345678"
    with pytest.raises(GofileError):
        envelope.decrypt_stream(io.BytesIO(prefix), io.BytesIO(), passphrase="x")
    with pytest.raises(GofileError):
        envelope.decrypt_stream(io.BytesIO(prefix + b"\x00"), io.BytesIO(), passphrase="x")
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(prefix + b"\xff\xff\xff\xff" + b"x"), io.BytesIO(), passphrase="x"
        )
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(prefix + b"\x00\x00\x00\x02{}"), io.BytesIO(), passphrase="x"
        )
    # Frame size validation.
    bad = dict(header)
    bad["frame_bytes"] = 1
    bad_raw = envelope._header_bytes(bad)
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(envelope.MAGIC_V3 + len(bad_raw).to_bytes(4, "big") + bad_raw + b"12345678"),
            io.BytesIO(),
            passphrase="x",
        )
    # Malformed recipient entries and wrong passphrase type.
    bad_entries = dict(header)
    bad_entries["recipients"] = ["bad"]
    bad_raw = envelope._header_bytes(bad_entries)
    with pytest.raises(GofileError):
        envelope._unwrap_data_key(bad_entries, passphrase="x", private_key=None)
    with pytest.raises(GofileError):
        envelope._unwrap_data_key(
            {"recipients": [{"type": "other"}]}, passphrase=None, private_key=None
        )
    with pytest.raises(GofileError):
        envelope._unwrap(bad_entries["recipients"][0], b"0" * 32)  # type: ignore[arg-type]
    with pytest.raises(GofileError):
        envelope._unwrap({"nonce": "zz", "wrapped": "zz"}, b"0" * 32)
    with pytest.raises(GofileError):
        envelope._unwrap({"nonce": "00", "wrapped": "00"}, b"0" * 32)
    with pytest.raises(GofileError):
        envelope._passphrase_kek("x", "nope", b"0" * 16)
    # A malformed wrapped-key entry is a schema error, not a bad-password result.
    malformed = {"recipients": [{"type": "passphrase", "salt": "00", "nonce": "zz"}]}
    with pytest.raises(GofileError) as caught:
        envelope._unwrap_data_key(malformed, passphrase="x", private_key=None)
    assert caught.value.code == "SCHEMA_ERROR"
    # Authenticated final frame followed by unauthenticated bytes is rejected.
    valid = io.BytesIO()
    envelope.encrypt_stream(io.BytesIO(b"payload"), valid, passphrases=["x"])
    with pytest.raises(GofileError):
        envelope.decrypt_stream(
            io.BytesIO(valid.getvalue() + b"junk"), io.BytesIO(), passphrase="x"
        )
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"x" * 10), io.BytesIO(), passphrases=["x"], kdf="nope")


def test_hardening_budget_paths_and_extraction(tmp_path: Path) -> None:
    budget = ExtractionBudget(max_bytes=10, max_files=2)
    budget.reserve(5)
    budget.reserve(5)
    with pytest.raises(GofileError):
        budget.reserve(1, count_file=False)
    budget2 = ExtractionBudget(max_bytes=10, max_files=1)
    budget2.reserve(0)
    with pytest.raises(GofileError):
        budget2.reserve(0)
    with pytest.raises(GofileError):
        ExtractionBudget(max_bytes=0)
    with pytest.raises(GofileError):
        ExtractionBudget(max_files=0)
    with pytest.raises(GofileError):
        budget.reserve(-1)
    assert clean_member_path("a/b") == ("a", "b")
    assert clean_member_path("./a//b") == ("a", "b")
    for name in ("", "/", "..\\evil", "a/../../b", "bad\x00name"):
        with pytest.raises(GofileError):
            clean_member_path(name)
    target = extract_regular_file(
        io.BytesIO(b"payload"), tmp_path / "extract", "dir/file", budget=ExtractionBudget()
    )
    assert target.read_bytes() == b"payload"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(GofileError):
        extract_regular_file(
            io.BytesIO(b"x"), tmp_path / "extract", "dir/file", budget=ExtractionBudget()
        )
    link_root = tmp_path / "linkroot"
    link_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (link_root / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), link_root, "link/file", budget=ExtractionBudget())
    (tmp_path / "extract" / "dir" / "file").chmod(0o644)
    (tmp_path / "extract" / "dir").chmod(0o755)
    changed = safe_permissions(tmp_path / "extract")
    assert changed == {"files": 1, "directories": 1}
    assert safe_permissions(tmp_path / "extract") == {"files": 0, "directories": 0}
    (tmp_path / "extract" / "link").symlink_to(target)
    assert safe_permissions(tmp_path / "extract")["files"] == 0


def test_webui_and_health(tmp_path: Path) -> None:
    strong = "S3cret-WebUI-Token-0123456789-abcdefXYZ"
    metrics = Metrics()
    state = WebUIState(metrics)
    server = create_app(metrics, token=strong)
    assert server.url().startswith("http://127.0.0.1:8787/")
    server.port = 0
    server.start()
    try:
        url = server.url()
        # The shell is public; the token stays in the fragment, never in the request URL.
        assert "?" not in url and url.endswith(f"#token={strong}")
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/") as response:
            body = response.read().decode()
            assert response.status == 200 and "gofile-tool" in body
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
        for asset, kind in (("static/app.js", "javascript"), ("static/app.css", "text/css")):
            with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/{asset}") as response:
                assert response.status == 200 and kind in response.headers["Content-Type"]
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/health", headers={"X-GFT-Token": strong}
        )
        with urllib.request.urlopen(request) as response:
            payload = json.loads(response.read())
            assert payload["ok"] and "uptime_seconds" in payload
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/health")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/health?token={strong}")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/api/nope", data=b"")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/nope")
    finally:
        server.stop()
    assert state.token != strong and len(state.token) >= 32
    remote = WebUIState(Metrics(), token=strong)
    from gofile_tool.webui import WebUIServer

    with pytest.raises(GofileError):
        WebUIServer(remote, host="0.0.0.0")
    with pytest.raises(GofileError):
        WebUIServer(remote, host="0.0.0.0", allow_remote=True)
    with pytest.raises(GofileError):
        WebUIServer(WebUIState(Metrics()), host="10.0.0.5", allow_remote=True)
    assert WebUIServer(remote, host="10.0.0.5", allow_remote=True)
