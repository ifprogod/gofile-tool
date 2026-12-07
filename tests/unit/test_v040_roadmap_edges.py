"""Edge-path coverage for optional dependencies and defensive branches."""

from __future__ import annotations

import builtins
import io
import os
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.controlplane import AuditLog
from gofile_tool.errors import GofileError
from gofile_tool.hardening import ExtractionBudget, _open_dirfd, extract_regular_file
from gofile_tool.integrations.mcp.scopes import ScopePolicy
from gofile_tool.jobs import scheduler as scheduler_module
from gofile_tool.jobs.backup_spec import BackupJob, _toml_loads, run_restore_drill
from gofile_tool.observability import Metrics
from gofile_tool.plugins import sdk
from gofile_tool.storage import base
from gofile_tool.storage.base import clean_key
from gofile_tool.storage.s3 import S3Storage
from gofile_tool.storage.sftp import SFTPStorage
from gofile_tool.storage.webdav import WebDAVStorage
from gofile_tool.transfers import decrypt_multi, encrypt_multi, envelope
from gofile_tool.webui import WebUIServer, WebUIState


def test_controlplane_skips_blank_audit_lines(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text("\n")
    assert AuditLog(path).verify()["ok"]


def test_mcp_scope_mismatch_token() -> None:
    policy = ScopePolicy({"gofile:delete", "gofile:admin"}, approval_ttl_seconds=100)
    token = policy.issue_approval("gofile_delete")["token"]
    policy._approvals[token] = ("gofile:read", "gofile_delete", 9999999999)
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token=token)


def test_backup_toml_without_tomllib(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name in ("tomllib", "tomli"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(GofileError):
        _toml_loads('a="b"')


def test_backup_restore_drill_handles_directories(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "sub" / "f").write_text("x")
    job = BackupJob("j", source, "folder")

    def fake_download(client: Any, folder: str, dest: Path, overwrite: bool) -> dict[str, Any]:
        (dest / "sub").mkdir(parents=True)
        (dest / "sub" / "f").write_text("x")
        return {"ok": True}

    monkeypatch.setattr("gofile_tool.transfers.archive.archive_download", fake_download)

    class DrillClient:
        def walk(self, folder_id: str) -> list[dict[str, Any]]:
            return [{"id": "b1", "name": "j.tar.gz", "createTime": 1}]

    result = run_restore_drill(DrillClient(), job, tmp_path / "drill")
    assert result["ok"] and result["expected_files"] == 1


def test_scheduler_wait_branch() -> None:
    scheduler = scheduler_module.Scheduler()
    scheduler.run_forever(scheduler_module.threading.Event(), poll_seconds=0.001, max_iterations=2)


def test_plugin_discovery_and_default_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = sdk.PluginManifest("p", "1.0.0", "1.0.0", "storage", lambda: "ok")
    entry = types.SimpleNamespace(name="p", load=lambda: manifest)
    collection = types.SimpleNamespace(select=lambda group: [entry])
    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: collection)
    registry = sdk.PluginRegistry()
    assert registry.discover() == 1
    assert registry.create("storage", "p") == "ok"
    bad_entry = types.SimpleNamespace(name="bad", load=lambda: object())
    monkeypatch.setattr(
        sdk.metadata,
        "entry_points",
        lambda: types.SimpleNamespace(select=lambda group: [bad_entry]),
    )
    with pytest.raises(GofileError):
        sdk.PluginRegistry().discover()
    legacy = {"gofile_tool.plugins": [entry]}

    class LegacyEntryPoints:
        def get(self, group: str, default: Any) -> Any:
            return legacy[group]

    monkeypatch.setattr(sdk.metadata, "entry_points", lambda: LegacyEntryPoints())
    assert sdk.PluginRegistry().discover() == 1
    assert sdk.default_registry() is sdk.default_registry()


def test_storage_clean_key_dot_and_empty() -> None:
    with pytest.raises(GofileError):
        clean_key(".")
    with pytest.raises(GofileError):
        clean_key("a/../b")
    with pytest.raises(GofileError):
        base.clean_key("../x")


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


def test_sftp_paramiko_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr("gofile_tool.storage.sftp.importlib.import_module", missing)
    with pytest.raises(GofileError):
        SFTPStorage("host", username="u", allow_unknown_host=True)._client()


def test_sftp_paramiko_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[Any] = []

    class Key:
        def __init__(self, fingerprint: str = "aa:bb") -> None:
            self.fingerprint = fingerprint

        def get_fingerprint(self) -> bytes:
            return bytes.fromhex(self.fingerprint.replace(":", ""))

    class Transport:
        def __init__(self, address: Any) -> None:
            self.address = address
            self.closed = False

        def get_remote_server_key(self) -> Key:
            return Key()

        def connect(self, **kwargs: Any) -> None:
            calls.append(kwargs)

        def close(self) -> None:
            self.closed = True

    class Ed25519Key:
        @staticmethod
        def from_private_key_file(path: str) -> str:
            return "private"

    class SFTPClient:
        @staticmethod
        def from_transport(transport: Any) -> str:
            return "sftp"

    fake = types.SimpleNamespace(
        Transport=Transport,
        Ed25519Key=Ed25519Key,
        SFTPClient=SFTPClient,
    )
    monkeypatch.setitem(sys.modules, "paramiko", fake)  # type: ignore[arg-type]
    keyfile = tmp_path / "key"
    keyfile.write_text("key")
    storage = SFTPStorage(
        "host", username="u", key_filename=str(keyfile), host_key_fingerprint="aabb"
    )
    assert storage._client() == "sftp"
    assert calls[-1]["pkey"] == "private"
    mismatch = SFTPStorage("host", username="u", host_key_fingerprint="ccdd")
    with pytest.raises(GofileError):
        mismatch._client()
    no_fp = SFTPStorage("host", username="u", allow_unknown_host=True)
    assert no_fp._client() == "sftp"
    with pytest.raises(GofileError):
        SFTPStorage("host", username="u")._client()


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


def test_envelope_file_symlink_refusal(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"data")
    target = tmp_path / "target"
    target.write_bytes(b"old")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, link, passphrases=["x"])
    assert target.read_bytes() == b"old"
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "missing")
    with pytest.raises(GofileError):
        envelope.encrypt_file(source, dangling, passphrases=["x"])
    temporary = tmp_path / "temporary"
    temporary.write_bytes(b"new")
    with pytest.raises(GofileError):
        envelope._publish_output(temporary, dangling)
    existing = tmp_path / "existing"
    existing.write_bytes(b"old")
    with pytest.raises(GofileError):
        envelope._publish_output(temporary, existing)
    with pytest.raises(GofileError):
        envelope._run_file_transform(source, dangling, lambda reader, writer: {})


def test_envelope_import_and_limit_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "cryptography.hazmat.primitives.ciphers":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(GofileError):
        envelope._aesgcm(b"0" * 32)
    monkeypatch.setattr(builtins, "__import__", real_import)
    with pytest.raises(GofileError):
        envelope._x25519_public_bytes("zz" * 32)
    with pytest.raises(GofileError):
        envelope.read_header(io.BytesIO(b"NOTGFT03"))
    monkeypatch.setattr(envelope, "MAX_HEADER_BYTES", 1)
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"x"), io.BytesIO(), passphrases=["x"])
    monkeypatch.setattr(envelope, "MAX_HEADER_BYTES", 1 << 20)
    monkeypatch.setattr(envelope, "FRAME_BYTES", 4)
    monkeypatch.setattr(envelope, "_FINAL_FLAG", 1)
    with pytest.raises(GofileError):
        envelope.encrypt_stream(io.BytesIO(b"abcdefgh"), io.BytesIO(), passphrases=["x"])
    monkeypatch.undo()
    source = tmp_path / "plain"
    source.write_bytes(b"roundtrip")
    enc = tmp_path / "enc"
    dec = tmp_path / "dec"
    assert encrypt_multi(source, enc, passphrases=["x"])["ok"]
    assert decrypt_multi(enc, dec, passphrase="x")["ok"]
    assert dec.read_bytes() == b"roundtrip"


def test_hardening_dirfd_and_portable_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(OSError):
        _open_dirfd(tmp_path, ["missing"])
    real_open = os.open

    def stage_fails(file: Any, flags: int, mode: int = 0o777, *, dir_fd: Any = None) -> int:
        if dir_fd is not None:
            raise OSError("simulated stage failure")
        return real_open(file, flags, mode)

    monkeypatch.setattr("gofile_tool.hardening.os.open", stage_fails)
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, "file", budget=ExtractionBudget())
    monkeypatch.undo()
    monkeypatch.setattr(
        "gofile_tool.hardening.os.link",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("simulated publish failure")),
    )
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, "file2", budget=ExtractionBudget())
    monkeypatch.undo()
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), tmp_path, ".", budget=ExtractionBudget())
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    from gofile_tool.hardening import safe_permissions

    assert safe_permissions(tmp_path)["files"] == 0

    class FakeOS:
        name = "nt"
        O_NOFOLLOW = 0
        O_WRONLY = os.O_WRONLY
        O_CREAT = os.O_CREAT
        O_EXCL = os.O_EXCL
        O_RDONLY = os.O_RDONLY

        def __getattr__(self, name: str) -> Any:
            return getattr(os, name)

    root = tmp_path / "portable"
    root.mkdir()
    monkeypatch.setattr("gofile_tool.hardening.os", FakeOS())
    target = extract_regular_file(
        io.BytesIO(b"portable"), root, "a/b/file", budget=ExtractionBudget()
    )
    assert target.read_bytes() == b"portable"
    monkeypatch.undo()
    root2 = tmp_path / "portable2"
    root2.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root2 / "link").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr("gofile_tool.hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root2, "link/file", budget=ExtractionBudget())
    monkeypatch.undo()
    root3 = tmp_path / "portable3"
    root3.mkdir()
    link = root3 / "file"
    link.symlink_to(tmp_path / "target")
    monkeypatch.setattr("gofile_tool.hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root3, "file", budget=ExtractionBudget())
    monkeypatch.undo()

    class PublishFailOS(FakeOS):
        def __getattr__(self, name: str) -> Any:
            if name == "link":
                return lambda *args, **kwargs: (_ for _ in ()).throw(OSError("publish"))
            return getattr(os, name)

    root4 = tmp_path / "portable4"
    root4.mkdir()
    monkeypatch.setattr("gofile_tool.hardening.os", PublishFailOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root4, "file", budget=ExtractionBudget())
    monkeypatch.undo()
    root5 = tmp_path / "portable5"
    root5.mkdir()
    (root5 / "file").write_bytes(b"existing")
    monkeypatch.setattr("gofile_tool.hardening.os", FakeOS())
    with pytest.raises(GofileError):
        extract_regular_file(io.BytesIO(b"x"), root5, "file", budget=ExtractionBudget())


def test_webui_remaining_branches() -> None:
    metrics = Metrics()
    state = WebUIState(metrics, token="S3cret-WebUI-Token-0123456789-abcdefXYZ")
    server = WebUIServer(state, port=0)
    # Stop before start and stop twice exercise both false branches.
    server.stop()
    server.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/",
            headers={"X-GFT-Token": "S3cret-WebUI-Token-0123456789-abcdefXYZ"},
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 200
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/nope",
            headers={"X-GFT-Token": "S3cret-WebUI-Token-0123456789-abcdefXYZ"},
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        assert caught.value.code == 404
        # A query-string token never authenticates; only the header does.
        query = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/health?token={state.token}", headers={}
        )
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(query)
        assert caught.value.code == 401
    finally:
        server.stop()
        server.stop()

    class FakeHTTPD:
        server_address = ("127.0.0.1", 12345)

        def serve_forever(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    foreground = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )
    original_httpd = foreground._httpd
    foreground._httpd = FakeHTTPD()  # type: ignore[assignment]
    assert foreground.start(background=False) is foreground
    foreground._httpd = original_httpd

    direct = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )
    direct._httpd = FakeHTTPD()  # type: ignore[assignment]
    direct.serve_forever()
    direct.stop()
    # serve_forever() creates a non-background server when one is not present.
    created = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )

    def fake_start(*, background: bool = True) -> WebUIServer:
        assert background is False
        created._httpd = FakeHTTPD()  # type: ignore[assignment]
        return created

    created.start = fake_start  # type: ignore[method-assign]
    created.serve_forever()


def test_webui_serve_forever_defensive_start_failure() -> None:
    server = WebUIServer(
        WebUIState(Metrics(), token="S3cret-WebUI-Token-0123456789-abcdefXYZ"), port=0
    )

    def failed_start(*, background: bool = True) -> WebUIServer:
        assert background is False
        return server

    server.start = failed_start  # type: ignore[method-assign]
    with pytest.raises(GofileError):
        server.serve_forever()


def test_envelope_malformed_recipient_fields_are_schema_errors() -> None:
    import json
    import struct

    def stream(entry: dict[str, Any]) -> Any:
        header = {
            "version": 3,
            "cipher": "AES-256-GCM",
            "frame_bytes": 1 << 20,
            "kdf": {"name": "pbkdf2", "version": 1},
            "recipients": [entry],
        }
        raw = json.dumps(header, separators=(",", ":")).encode()
        payload = (
            envelope.MAGIC_V3
            + struct.pack(">I", len(raw))
            + raw
            + b"12345678"
            + struct.pack(">I", envelope._FINAL_FLAG)
        )
        return io.BytesIO(payload)

    malformed = [
        {"type": "passphrase", "kdf": "pbkdf2", "salt": "zz", "nonce": "00", "wrapped": "00"},
        {"type": "passphrase", "kdf": "pbkdf2", "salt": "00", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "zz", "ephemeral": "00", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "00" * 16, "ephemeral": "zz", "nonce": "00", "wrapped": "00"},
        {"type": "x25519", "salt": "00" * 16, "ephemeral": "00", "nonce": "00", "wrapped": "00"},
    ]
    for entry in malformed:
        with pytest.raises(GofileError) as caught:
            envelope.decrypt_stream(
                stream(entry), io.BytesIO(), passphrase="pw", private_key="11" * 32
            )
        assert caught.value.code == "SCHEMA_ERROR"
    with pytest.raises(GofileError) as caught:
        envelope._entry_bytes({}, "salt", 16)
    assert caught.value.code == "SCHEMA_ERROR"
    with pytest.raises(GofileError) as caught:
        envelope._entry_bytes({"salt": None}, "salt", 16)
    assert caught.value.code == "SCHEMA_ERROR"

    valid_header, _ = envelope.build_header(passphrases=["pw"], kdf="pbkdf2")
    for value in ("x", None, [], {}, True):
        header = dict(valid_header)
        header["frame_bytes"] = value
        raw = json.dumps(header, separators=(",", ":")).encode()
        payload = (
            envelope.MAGIC_V3
            + struct.pack(">I", len(raw))
            + raw
            + b"12345678"
            + struct.pack(">I", envelope._FINAL_FLAG)
        )
        with pytest.raises(GofileError) as caught:
            envelope.decrypt_stream(io.BytesIO(payload), io.BytesIO(), passphrase="pw")
        assert caught.value.code == "SCHEMA_ERROR"
