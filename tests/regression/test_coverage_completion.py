"""Targeted regression tests that close the 100% coverage contract."""

from __future__ import annotations

import io
import json
import os
import tarfile
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool.api.transport import Transport
from gofile_tool.cli import engine, extended_commands, output, v030_handlers
from gofile_tool.cli.parser import build_parser
from gofile_tool.cli.tui import render_tui_snapshot, run_interactive_tui
from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive


class _Resp:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers: dict[str, str] = {}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _Provider:
    def get(self, token: str, timeout: float = 45) -> str:  # noqa: ARG002
        return "website-token"


class _Session:
    def __init__(self, responder: Any) -> None:
        self._responder = responder

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        return self._responder(method, url, **kwargs)


def _transport(responder: Any, *, retries: int = 0) -> Transport:
    client = Transport(
        token="token",
        provider=_Provider(),
        auth_mode="api",
        retries=retries,
        adaptive_rate=True,
    )
    client.session = lambda: _Session(responder)  # type: ignore[method-assign]
    return client


def test_transport_keyring_and_aimd_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr(
        "gofile_tool.authentication.keyring_store.get_keyring_secret",
        lambda spec: "keyring-token",
    )
    keyed = Transport(provider=_Provider(), auth_mode="api", keyring_account="acct", token=None)
    assert keyed.token == "keyring-token"

    client = _transport(lambda *a, **k: _Resp(200, {"status": "ok", "data": {"x": 1}}))
    assert client.request("GET", "/contents/x", auth=False)["data"] == {"x": 1}
    assert client.aimd is not None
    assert client.aimd.snapshot()["in_flight"] == 0


def test_transport_aimd_network_and_api_error_paths() -> None:
    def network_failure(*args: Any, **kwargs: Any) -> Any:
        raise requests.ConnectionError("offline")

    client = _transport(network_failure)
    with pytest.raises(GofileError, match="connection error"):
        client.request("GET", "/contents/x", auth=False)
    assert client.aimd is not None and client.aimd.throttles == 1

    limited = _transport(lambda *a, **k: _Resp(429, {"status": "error-rateLimit"}))
    with pytest.raises(GofileError) as rate:
        limited.request("GET", "/contents/x", auth=False)
    assert rate.value.code == "RATE_LIMIT"
    assert limited.aimd is not None and limited.aimd.throttles == 1

    denied = _transport(lambda *a, **k: _Resp(403, {"status": "error-notOwner"}))
    with pytest.raises(GofileError) as forbidden:
        denied.request("GET", "/contents/x", auth=False)
    assert forbidden.value.code == "ACCESS_DENIED"
    assert denied.aimd is not None and denied.aimd.throttles == 0


def test_engine_keyring_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "gofile_tool.authentication.keyring_store.get_keyring_secret",
        lambda spec: f"token-for:{spec}",
    )
    args = build_parser().parse_args(["download", "abc", "--token-keyring", "acct"])
    engine._resolve_token(args)
    assert args.token == "token-for:gofile-tool:acct"


def test_engine_adaptive_rate_and_webhook_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    created: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            created.update(kwargs)
            self.token = kwargs.get("token")
            self.token_callback: Any = None
            self.warnings: list[str] = []

        def close(self) -> None:
            return None

    sent: list[tuple[str, str, dict[str, Any], str | None]] = []
    monkeypatch.setattr(engine, "Gofile", FakeClient)
    monkeypatch.setattr(engine, "execute", lambda *a, **k: {"done": True})
    monkeypatch.setattr(
        "gofile_tool.jobs.webhooks.send_webhook",
        lambda url, event, envelope, signing_key=None: sent.append(
            (url, event, envelope, signing_key)
        ),
    )
    monkeypatch.setenv("GFT_HOOK_SECRET", "secret")
    envelope, code, _ = engine.run(
        [
            "download",
            "abc",
            "--adaptive-rate",
            "--webhook-url",
            "https://example.com/hook",
            "--webhook-secret-env",
            "GFT_HOOK_SECRET",
        ]
    )
    assert code == 0 and envelope["ok"] is True
    assert created["adaptive_rate"] is True
    assert sent[0][0] == "https://example.com/hook"
    assert sent[0][1] == "gft.download.completed"
    assert sent[0][3] == "secret"

    monkeypatch.delenv("GFT_HOOK_SECRET", raising=False)
    envelope, code, _ = engine.run(
        [
            "download",
            "abc",
            "--webhook-url",
            "https://example.com/hook",
            "--webhook-secret-env",
            "GFT_HOOK_SECRET",
        ]
    )
    assert code != 0
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_output_rendered_payload(capsys: pytest.CaptureFixture[str]) -> None:
    envelope = output.empty_envelope()
    envelope.update(ok=True, command="tui", data={"rendered": "plain text"})
    output.emit(envelope, "rich", True)
    captured = capsys.readouterr()
    assert "plain text" in captured.out


def test_v030_handler_error_and_convenience_paths(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="requires --sign-key-env"):
        v030_handlers.run_sign_command(
            Namespace(target=str(tmp_path / "missing"), sign_key_env=None, out=None)
        )
    os.environ["KEY"] = "00" * 32
    try:
        with pytest.raises(GofileError, match="Manifest file not found"):
            v030_handlers.run_sign_command(
                Namespace(target=str(tmp_path / "missing"), sign_key_env="KEY", out=None)
            )
        list_payload = tmp_path / "list.json"
        list_payload.write_text("[]", encoding="utf-8")
        with pytest.raises(GofileError, match="Manifest root must be a JSON object"):
            v030_handlers.run_sign_command(
                Namespace(target=str(list_payload), sign_key_env="KEY", out=None)
            )
        with pytest.raises(GofileError, match="requires --verify-pubkey"):
            v030_handlers.run_verify_sig_command(
                Namespace(target=str(list_payload), verify_pubkey=None)
            )
        with pytest.raises(GofileError, match="Manifest file not found"):
            v030_handlers.run_verify_sig_command(
                Namespace(target=str(tmp_path / "none"), verify_pubkey="ab")
            )
        with pytest.raises(GofileError, match="Manifest root must be a JSON object"):
            v030_handlers.run_verify_sig_command(
                Namespace(target=str(list_payload), verify_pubkey="ab")
            )
        with pytest.raises(GofileError, match="requires --member"):
            v030_handlers.run_archive_extract_command(
                object(), Namespace(target="x", member=None, file_name=None, out="."), None
            )
    finally:
        os.environ.pop("KEY", None)

    generated = v030_handlers.run_keygen_command(
        Namespace(out=None, key_type="ed25519", force=False, passphrase_env=None)
    )
    assert generated["ok"] is True and generated["algorithm"] == "ed25519"

    with pytest.raises(GofileError, match="requires --folder-id"):
        v030_handlers.run_repo_command(
            object(), Namespace(repo_action="snapshots", folder_id=None, target=None), {}
        )
    with pytest.raises(GofileError, match="repo backup requires"):
        v030_handlers.run_repo_command(
            object(),
            Namespace(
                repo_action="backup",
                folder_id="f",
                target=None,
                key_env=None,
                sign_key_env=None,
                workers=1,
            ),
            {},
        )
    with pytest.raises(GofileError, match="Unsupported repo action"):
        v030_handlers.run_repo_command(
            object(),
            Namespace(
                repo_action="unknown",
                folder_id="f",
                target="t",
                key_env=None,
                sign_key_env=None,
                workers=1,
            ),
            {},
        )
    with pytest.raises(GofileError, match="keepalive mutates"):
        v030_handlers.run_lifecycle_command(
            object(), Namespace(lifecycle_action="keepalive", yes=False)
        )
    with pytest.raises(GofileError, match="heal requires"):
        v030_handlers.run_lifecycle_command(
            object(), Namespace(lifecycle_action="heal", folder_id=None, target="x", workers=1)
        )
    with pytest.raises(GofileError, match="Unsupported lifecycle action"):
        v030_handlers.run_lifecycle_command(object(), Namespace(lifecycle_action="unknown"))
    with pytest.raises(GofileError, match="watch requires"):
        v030_handlers.run_watch_command(
            object(), Namespace(folder_id=None, target="x", workers=1), {}
        )
    with pytest.raises(GofileError, match="git-lfs requires"):
        v030_handlers.run_git_lfs_command(object(), Namespace(folder_id=None, target=None))


def test_atomic_json_collision_and_race(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dest = tmp_path / "out.json"
    dest.write_text("old", encoding="utf-8")
    with pytest.raises(GofileError) as collision:
        v030_handlers._atomic_write_json(dest, {"a": 1}, overwrite=False)
    assert collision.value.code == "COLLISION"

    fresh = tmp_path / "fresh.json"

    def race(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(v030_handlers.os, "link", race)
    with pytest.raises(GofileError) as raced:
        v030_handlers._atomic_write_json(fresh, {"a": 1}, overwrite=False)
    assert raced.value.code == "COLLISION"


def test_serve_command_dry_run_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    class Server:
        server_address = (b"127.0.0.1", 8080)

        def __init__(self) -> None:
            self.closed = False
            self.handled = 0

        def handle_request(self) -> None:
            self.handled += 1

        def serve_forever(self) -> None:
            return None

        def server_close(self) -> None:
            self.closed = True

    servers: list[Server] = []

    def factory(*args: Any, **kwargs: Any) -> Server:
        srv = Server()
        servers.append(srv)
        return srv

    monkeypatch.setattr("gofile_tool.gateways.create_http_gateway", factory)
    monkeypatch.setattr("gofile_tool.gateways.create_webdav_gateway", factory)
    monkeypatch.setattr("gofile_tool.gateways.create_s3_gateway", factory)
    base = dict(
        protocol="http",
        bind_host="127.0.0.1",
        port=8080,
        target="t",
        gateway_auth_env=None,
        key_env=None,
        identity_key_env=None,
        bucket="b",
    )
    dry = v030_handlers.run_serve_command(
        object(), Namespace(**{**base, "serve_requests": -1}), None
    )
    assert dry["dry_run"] is True and servers[-1].closed is True
    bounded = v030_handlers.run_serve_command(
        object(), Namespace(**{**base, "serve_requests": 2}), None
    )
    assert bounded["served_requests"] == 2 and servers[-1].handled == 2
    forever = v030_handlers.run_serve_command(
        object(), Namespace(**{**base, "protocol": "webdav", "serve_requests": 0}), None
    )
    assert forever["protocol"] == "webdav" and servers[-1].closed is True
    s3 = v030_handlers.run_serve_command(
        object(), Namespace(**{**base, "protocol": "s3", "serve_requests": 0}), None
    )
    assert s3["protocol"] == "s3"


def test_tui_command_render_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "gofile_tool.cli.tui.collect_tui_snapshot",
        lambda *a, **k: {
            "ok": True,
            "local_root": str(tmp_path),
            "local_entries": [],
            "remote_target": None,
            "remote_name": "",
            "remote_entries": [],
            "quota": None,
        },
    )
    monkeypatch.setattr(
        "gofile_tool.cli.tui.render_tui_snapshot", lambda snap, no_color=False: "TUI"
    )
    args = Namespace(
        json=False, once=True, format="rich", out=str(tmp_path), target=None, no_color=False
    )
    result = v030_handlers.run_tui_command(object(), args, None)
    assert result["rendered"] == "TUI"
    args_json = Namespace(
        json=True, once=True, format="auto", out=str(tmp_path), target=None, no_color=False
    )
    result_json = v030_handlers.run_tui_command(object(), args_json, None)
    assert "rendered" not in result_json


def test_client_wrapper_methods(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.client import Gofile

    monkeypatch.setattr("gofile_tool.client.pack_inspect", lambda *a, **k: {"m": "inspect"})
    monkeypatch.setattr(
        "gofile_tool.client.archive_extract_member", lambda *a, **k: {"m": "extract"}
    )
    monkeypatch.setattr("gofile_tool.client.repo_snapshots", lambda *a, **k: {"m": "snaps"})
    monkeypatch.setattr("gofile_tool.client.repo_check", lambda *a, **k: {"m": "check"})
    monkeypatch.setattr("gofile_tool.client.lifecycle_audit", lambda *a, **k: {"m": "audit"})
    monkeypatch.setattr(
        "gofile_tool.client.lifecycle_keepalive", lambda *a, **k: {"m": "keepalive"}
    )
    monkeypatch.setattr("gofile_tool.client.lifecycle_heal", lambda *a, **k: {"m": "heal"})
    monkeypatch.setattr("gofile_tool.client.watch_directory", lambda *a, **k: {"m": "watch"})

    client = Gofile(token="t", auth_mode="api")
    try:
        assert client.pack_inspect("c") == {"m": "inspect"}
        assert client.archive_extract_member("c", "m", tmp_path) == {"m": "extract"}
        assert client.repo_snapshots("f") == {"m": "snaps"}
        assert client.repo_check("f") == {"m": "check"}
        assert client.lifecycle_audit("f") == {"m": "audit"}
        assert client.lifecycle_keepalive("f") == {"m": "keepalive"}
        assert client.lifecycle_heal(tmp_path, "f") == {"m": "heal"}
        assert client.watch(tmp_path, "f") == {"m": "watch"}
    finally:
        client.close()


def test_extended_dispatch_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: dict[str, Any] = {}

    def record(name: str) -> Any:
        def handler(*args: Any, **kwargs: Any) -> dict[str, Any]:
            calls[name] = kwargs
            return {"ok": True}

        return handler

    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", record("pack_upload"))
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", record("pack_download"))
    monkeypatch.setattr("gofile_tool.transfers.archive.archive_upload", record("archive_upload"))
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", record("archive_download")
    )
    monkeypatch.setattr("gofile_tool.transfers.sync.sync_push", record("sync_push"))
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_bidirectional",
        lambda *a, **k: {"ok": True},
    )

    monkeypatch.setenv("SIGN_KEY", "ab" * 32)
    args = build_parser().parse_args(
        [
            "pack-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--parity-shards",
            "2",
            "--sign-key-env",
            "SIGN_KEY",
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["pack_upload"]["parity_shards"] == 2
    assert calls["pack_upload"]["sign_private_key"] == "ab" * 32

    monkeypatch.delenv("SIGN_KEY", raising=False)
    with pytest.raises(GofileError, match="--sign-key-env"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        [
            "pack-download",
            "code",
            "--direct-unpack",
            "--verify-pubkey",
            "cd" * 32,
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["pack_download"]["direct_unpack"] is True
    assert calls["pack_download"]["verify_pubkey"] == "cd" * 32

    args = build_parser().parse_args(
        [
            "archive-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--archive-compression",
            "none",
        ]
    )
    guest = type("Guest", (), {"token": "t"})()
    assert extended_commands.execute_extended(guest, args, None) == {"ok": True}
    assert calls["archive_upload"]["with_index"] is True

    args = build_parser().parse_args(
        [
            "archive-upload",
            str(tmp_path),
            "--folder-id",
            "f",
            "--archive-compression",
            "zstd",
            "--kdf",
            "argon2id",
            "--recipient-pubkey",
            "ef" * 32,
        ]
    )
    assert extended_commands.execute_extended(guest, args, None) == {"ok": True}
    assert calls["archive_upload"]["compression"] == "zstd"
    assert calls["archive_upload"]["kdf"] == "argon2id"
    assert calls["archive_upload"]["recipient_pubkey"] == "ef" * 32

    monkeypatch.setenv("IDENTITY", "11" * 32)
    args = build_parser().parse_args(["archive-download", "code", "--identity-key-env", "IDENTITY"])
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["archive_download"]["private_key"] == "11" * 32
    monkeypatch.delenv("IDENTITY", raising=False)
    with pytest.raises(GofileError, match="--identity-key-env"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        ["sync", str(tmp_path), "--folder-id", "f", "--hash-cache", str(tmp_path / "h.db")]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert calls["sync_push"]["hash_cache"] == str(tmp_path / "h.db")

    args = build_parser().parse_args(
        ["sync", str(tmp_path), "--folder-id", "f", "--bidirectional", "--pull"]
    )
    with pytest.raises(GofileError, match="cannot be combined"):
        extended_commands.execute_extended(object(), args, None)
    args = build_parser().parse_args(["sync", str(tmp_path), "--bidirectional"])
    with pytest.raises(GofileError, match="requires --folder-id"):
        extended_commands.execute_extended(object(), args, None)


def test_extended_crypto_and_batch_branches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    crypto_calls: dict[str, Any] = {}

    def record_crypto(name: str) -> Any:
        def handler(*args: Any, **kwargs: Any) -> dict[str, Any]:
            crypto_calls[name] = (args, kwargs)
            return {"ok": True}

        return handler

    monkeypatch.setattr(
        "gofile_tool.transfers.crypto.encrypt_filename",
        lambda name, secret: f"enc-{name}",
    )
    monkeypatch.setattr("gofile_tool.transfers.crypto.encrypt_file", record_crypto("encrypt"))
    monkeypatch.setattr("gofile_tool.transfers.crypto.decrypt_file", record_crypto("decrypt"))
    monkeypatch.setenv("PASSPHRASE", "pw")
    monkeypatch.setenv("IDENTITY", "22" * 32)

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "-o",
            str(tmp_path / "out"),
            "--key-env",
            "PASSPHRASE",
            "--encrypt-filenames",
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert str(crypto_calls["encrypt"][0][1]).endswith("enc-out")

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "-o",
            str(tmp_path / "out2"),
            "--recipient-pubkey",
            "44" * 32,
            "--encrypt-filenames",
        ]
    )
    with pytest.raises(GofileError, match="--encrypt-filenames requires"):
        extended_commands.execute_extended(object(), args, None)

    args = build_parser().parse_args(
        [
            "encrypt",
            str(tmp_path / "f"),
            "--key-env",
            "PASSPHRASE",
            "--kdf",
            "argon2id",
            "--recipient-pubkey",
            "33" * 32,
            "-o",
            str(tmp_path / "out3"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert crypto_calls["encrypt"][1]["kdf"] == "argon2id"

    args = build_parser().parse_args(["decrypt", str(tmp_path / "f"), "-o", str(tmp_path / "dec1")])
    with pytest.raises(GofileError, match="decrypt requires"):
        extended_commands.execute_extended(object(), args, None)
    args = build_parser().parse_args(
        [
            "decrypt",
            str(tmp_path / "f"),
            "--key-env",
            "PASSPHRASE",
            "-o",
            str(tmp_path / "dec2"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    args = build_parser().parse_args(
        [
            "decrypt",
            str(tmp_path / "f"),
            "--identity-key-env",
            "IDENTITY",
            "-o",
            str(tmp_path / "dec3"),
        ]
    )
    assert extended_commands.execute_extended(object(), args, None) == {"ok": True}
    assert crypto_calls["decrypt"][1]["private_key"] == "22" * 32

    target_file = tmp_path / "targets.txt"
    target_file.write_text("abc\n", encoding="utf-8")
    downloads: list[dict[str, Any]] = []

    class BatchClient:
        def download(self, code: str, outdir: Path, **kwargs: Any) -> list[dict[str, Any]]:
            downloads.append(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(
        [
            "batch",
            str(target_file),
            "--segments",
            "2",
            "--resume-segments",
        ]
    )
    result = extended_commands.execute_extended(BatchClient(), args, None)
    assert result["failed"] == 0
    assert downloads[0]["segments"] == 2
    assert downloads[0]["resume_segments"] is True


def test_archive_helper_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert archive._safe_extracted_mode(0o4755, directory=True) == 0o700
    with pytest.raises(GofileError, match="frame size"):
        archive._write_seekable_zstd_from_tar(
            tmp_path / "in.tar", tmp_path / "out.tar.zst", frame_size=1024
        )
    frames = [b"abcd", b"efgh"]
    assert list(archive._iter_exact_frames([b"", frames[0], b"", frames[1]], [4, 4])) == frames
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        list(archive._iter_exact_frames([b"abc"], [4]))


def _simple_tar(path: Path, entries: list[tuple[str, bytes, int]]) -> Path:
    with tarfile.open(path, "w") as tf:
        for name, data, mode in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))
    return path


def test_archive_extraction_dirfd_error_edges(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o644)])
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a.txt").symlink_to(tmp_path / "outside")
    with pytest.raises(GofileError, match="Symlink target blocked"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    (dest / "a.txt").unlink()

    def fail_root(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if Path(path) == dest:
            raise OSError("no dirfd")
        return real_open(path, flags, *args, **kwargs)

    real_open = os.open
    monkeypatch.setattr(archive.os, "open", fail_root)
    fallback_out = archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "fallback-root")
    assert fallback_out == ["a.txt"]
    monkeypatch.setattr(archive.os, "open", real_open)

    nested = _simple_tar(tmp_path / "nested.tar", [("dir/a.txt", b"x", 0o644)])

    def fail_mkdir(path: Any, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if path == "dir":
            raise OSError("mkdir denied")
        return real_mkdir(path, mode, dir_fd=dir_fd)

    real_mkdir = os.mkdir
    monkeypatch.setattr(archive.os, "mkdir", fail_mkdir)
    with pytest.raises(GofileError, match="Cannot create directory"):
        archive.SafeTarExtractor.extract_all(nested, tmp_path / "mkdir-denied")
    monkeypatch.setattr(archive.os, "mkdir", real_mkdir)

    def fail_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == "a.txt":
            raise OSError("stat denied")
        return real_stat(path, *args, **kwargs)

    real_stat = os.stat
    monkeypatch.setattr(archive.os, "stat", fail_stat)
    with pytest.raises(GofileError, match="Cannot inspect extraction target"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "stat-denied")
    monkeypatch.setattr(archive.os, "stat", real_stat)

    overwrite_dir = tmp_path / "overwrite"
    overwrite_dir.mkdir()
    (overwrite_dir / "a.txt").write_bytes(b"old")

    def fail_rename(*args: Any, **kwargs: Any) -> None:
        raise OSError("rename denied")

    monkeypatch.setattr(archive.os, "rename", fail_rename)
    with pytest.raises(GofileError, match="Cannot publish"):
        archive.SafeTarExtractor.extract_all(tar_path, overwrite_dir, overwrite=True)
    monkeypatch.setattr(archive.os, "rename", os.rename)

    def link_exists(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(archive.os, "link", link_exists)
    with pytest.raises(GofileError) as collision:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "link-race")
    assert collision.value.code == "COLLISION"
    monkeypatch.setattr(archive.os, "link", os.link)

    def link_denied(*args: Any, **kwargs: Any) -> None:
        raise OSError("link denied")

    monkeypatch.setattr(archive.os, "link", link_denied)
    with pytest.raises(GofileError, match="Cannot publish"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "link-denied")
    monkeypatch.setattr(archive.os, "link", os.link)

    non_dir = tmp_path / "non-dir"
    non_dir.mkdir()
    (non_dir / "d").write_bytes(b"file")
    dir_tar = tmp_path / "dir.tar"
    with tarfile.open(dir_tar, "w"):
        pass
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("d")
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        tf.addfile(info)
    with pytest.raises(GofileError, match="Directory target is not a directory"):
        archive.SafeTarExtractor.extract_all(dir_tar, non_dir)

    def fail_file_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if str(path).startswith(".a.txt.gft-"):
            raise OSError("create denied")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(archive.os, "open", fail_file_open)
    with pytest.raises(GofileError, match="Cannot create"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "create-denied")
    monkeypatch.setattr(archive.os, "open", real_open)


def test_archive_extraction_fallback_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(archive, "_DIRFD_SUPPORTED", False)
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o755)])
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a.txt").symlink_to(tmp_path / "outside")
    with pytest.raises(GofileError, match="Symlink target blocked"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    (dest / "a.txt").unlink()

    outside = tmp_path / "outside-dir"
    outside.mkdir()
    (dest / "escape").symlink_to(outside, target_is_directory=True)
    escape_tar = _simple_tar(tmp_path / "escape.tar", [("escape/pwn.txt", b"x", 0o644)])
    with pytest.raises(GofileError, match="escapes destination"):
        archive.SafeTarExtractor.extract_all(escape_tar, dest)
    (dest / "escape").unlink()

    dir_tar = tmp_path / "dir.tar"
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("sub")
        info.type = tarfile.DIRTYPE
        tf.addfile(info)
        info2 = tarfile.TarInfo("sub/a.txt")
        info2.size = 1
        info2.mode = 0o755
        tf.addfile(info2, io.BytesIO(b"x"))
    out = archive.SafeTarExtractor.extract_all(dir_tar, tmp_path / "dir-out")
    assert out == ["sub/a.txt"]

    collision_dir = tmp_path / "collision"
    collision_dir.mkdir()
    (collision_dir / "a.txt").write_bytes(b"old")
    with pytest.raises(GofileError) as collision:
        archive.SafeTarExtractor.extract_all(tar_path, collision_dir)
    assert collision.value.code == "COLLISION"

    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, member: None)
    with pytest.raises(GofileError, match="Unreadable tar member"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "unreadable")
    monkeypatch.undo()
    monkeypatch.setattr(archive, "_DIRFD_SUPPORTED", False)

    replaced = archive.SafeTarExtractor.extract_all(tar_path, collision_dir, overwrite=True)
    assert replaced == ["a.txt"]
    assert (collision_dir / "a.txt").read_bytes() == b"x"

    original_link = os.link

    def link_exists(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(archive.os, "link", link_exists)
    with pytest.raises(GofileError) as link_collision:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "fallback-race")
    assert link_collision.value.code == "COLLISION"
    monkeypatch.setattr(archive.os, "link", original_link)


def _zst_client(tmp_path: Path) -> Any:
    from tests.unit.transfers.test_transfer_engines import InMemoryGofileRepoClient

    src = tmp_path / "zsrc"
    src.mkdir(exist_ok=True)
    (src / "a.txt").write_bytes(b"alpha" * 100)
    client = InMemoryGofileRepoClient()
    client.folders["z"] = {"id": "z", "name": "z", "type": "folder", "children": {}}
    archive.archive_upload(client, src, folder_id="z", compression="zst", with_index=True)
    return client


def _mutate_zst_index(client: Any, mutator: Any) -> str:
    index_item = next(
        item
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(archive.INDEX_SUFFIX)
    )
    url = str(index_item["link"])
    doc = json.loads(client.http_blobs[url].decode("utf-8"))
    mutator(doc)
    client.http_blobs[url] = json.dumps(doc).encode("utf-8")
    return url


def test_archive_zstd_index_schema_and_integrity_edges(tmp_path: Path) -> None:
    from tests.unit.transfers.test_transfer_engines import FakeResp

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(chunks=[]))
    with pytest.raises(GofileError, match="no frame map"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o1")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(chunks=[1]))
    with pytest.raises(GofileError, match="Malformed zstd frame map"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o2")

    client = _zst_client(tmp_path)
    _mutate_zst_index(
        client,
        lambda doc: doc["chunks"][0].update(uncompressed_offset=10_000_000),
    )
    with pytest.raises(GofileError, match="no covering zstd frames"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o3")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc.update(compression="gz"))
    with pytest.raises(GofileError, match="Unsupported `.gftidx` compression"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o4")

    client = _zst_client(tmp_path)
    archive_url = next(
        str(item["link"])
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    client.get_hook = lambda url, headers, kw: (
        FakeResp(200, b"", {}) if url == archive_url and "Range" in headers else None
    )
    with pytest.raises(GofileError, match="Archive member range fetch failed with HTTP 200"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o5")

    client = _zst_client(tmp_path)
    archive_url = next(
        str(item["link"])
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    body = client.http_blobs[archive_url]
    client.http_blobs[archive_url] = b"not-a-zstd-frame" + body[len(b"not-a-zstd-frame") :]
    client.get_hook = None
    with pytest.raises(GofileError, match="Invalid compressed zstd frame"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o6")

    client = _zst_client(tmp_path)
    _mutate_zst_index(client, lambda doc: doc["chunks"][0].update(sha256="0" * 64))
    with pytest.raises(GofileError, match="Compressed frame failed verification"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o7")

    client = _zst_client(tmp_path)
    _mutate_zst_index(
        client,
        lambda doc: doc["members"]["a.txt"].update(
            size=int(doc["members"]["a.txt"]["size"]) + 20_000
        ),
    )
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "o8")


def test_tui_snapshot_and_interactive_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.cli import tui

    class Client:
        token = "t"

        def manage(self, action: str) -> dict[str, Any]:
            return {"data": {"rootFolder": "rootid"}}

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "name": "root",
                    "children": [
                        {"id": "d1", "name": "folder", "type": "folder", "size": 0},
                        {"id": "f1", "name": "file", "type": "file", "size": 2048},
                    ],
                }
            }

    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda client: {"storage_bytes": 1})
    snap = tui.collect_tui_snapshot(Client(), local_dir=tmp_path)
    assert snap["remote_target"] == "rootid"
    assert snap["remote_entries"][0]["name"] == "folder/"
    assert snap["remote_entries"][1]["name"] == "file"
    assert "Storage" in render_tui_snapshot(snap)

    class FailingQuota(Client):
        def manage(self, action: str) -> dict[str, Any]:
            raise RuntimeError("quota unavailable")

    monkeypatch.setattr(
        "gofile_tool.api.quota.compute_quota", lambda client: (_ for _ in ()).throw(RuntimeError())
    )
    failed = tui.collect_tui_snapshot(FailingQuota(), local_dir=tmp_path / "missing")
    assert failed["quota"] is None
    assert failed["remote_entries"] == []

    snapshots = [
        {
            "local_root": ".",
            "local_entries": [],
            "remote_target": "rootid",
            "remote_name": "root",
            "remote_entries": [{"id": "d1", "name": "folder/", "type": "folder", "size": 0}],
            "quota": None,
        }
    ]
    monkeypatch.setattr(tui, "collect_tui_snapshot", lambda *a, **k: snapshots[0])
    monkeypatch.setattr(tui, "render_tui_snapshot", lambda *a, **k: "frame")
    answers = iter(["ls child", "back", "ls ", "cd folder", "unknown", "q"])
    result = run_interactive_tui(
        object(),
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["ok"] is True and result["steps"] == 6
    assert result["final_target"] == "d1"

    def eof(prompt: str) -> str:
        raise EOFError

    assert run_interactive_tui(object(), input_fn=eof, output_fn=lambda text: None)["steps"] == 1


def test_download_dispatch_resume_segments() -> None:
    from gofile_tool.cli import commands

    captured: dict[str, Any] = {}

    class Client:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            captured.update(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(["download", "abc", "--segments", "2", "--resume-segments"])
    envelope = output.empty_envelope()
    result = commands.execute(Client(), args, None, envelope)
    assert result["failed"] == 0
    assert captured["segments"] == 2
    assert captured["resume_segments"] is True


def test_extended_v030_dispatch_table(monkeypatch: pytest.MonkeyPatch) -> None:
    handlers = {
        "keygen": "run_keygen_command",
        "sign": "run_sign_command",
        "verify-sig": "run_verify_sig_command",
        "pack-inspect": "run_pack_inspect_command",
        "archive-extract": "run_archive_extract_command",
        "repo": "run_repo_command",
        "lifecycle": "run_lifecycle_command",
        "watch": "run_watch_command",
        "git-lfs": "run_git_lfs_command",
        "serve": "run_serve_command",
        "tui": "run_tui_command",
    }
    calls: list[str] = []
    for command, handler in handlers.items():
        monkeypatch.setattr(
            f"gofile_tool.cli.v030_handlers.{handler}",
            lambda *a, _command=command, **k: calls.append(_command) or {"cmd": _command},
        )
    for command in handlers:
        args = Namespace(
            cmd=command,
            include=None,
            exclude=None,
            min_size=0,
            max_size=None,
            max_files=0,
            target=None,
            out=".",
            workers=1,
        )
        assert extended_commands.execute_extended(object(), args, None) == {"cmd": command}
    assert calls == list(handlers)


def test_repo_check_and_git_lfs_and_interactive_tui(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "gofile_tool.transfers.repo.repo_check",
        lambda client, folder_id, prune=False, passphrase=None: {
            "folder": folder_id,
            "prune": prune,
        },
    )
    base = dict(
        repo_action="check",
        folder_id="f",
        target="t",
        key_env=None,
        sign_key_env=None,
        workers=1,
        yes=False,
        prune=False,
    )
    assert v030_handlers.run_repo_command(object(), Namespace(**base), {}) == {
        "folder": "f",
        "prune": False,
    }
    with pytest.raises(GofileError, match="requires --yes"):
        v030_handlers.run_repo_command(object(), Namespace(**{**base, "prune": True}), {})
    assert v030_handlers.run_repo_command(
        object(), Namespace(**{**base, "prune": True, "yes": True}), {}
    ) == {"folder": "f", "prune": True}

    lfs = v030_handlers.run_git_lfs_command(
        object(), Namespace(folder_id="folder", target=None, lfs_mode="config")
    )
    assert "folder" in json.dumps(lfs)

    monkeypatch.setattr(
        "gofile_tool.cli.tui.run_interactive_tui",
        lambda *a, **k: {"ok": True, "steps": 7, "final_target": "x"},
    )
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    args = Namespace(
        json=False,
        once=False,
        format="auto",
        out=str(tmp_path),
        target=None,
        no_color=False,
    )
    assert v030_handlers.run_tui_command(object(), args, None)["steps"] == 7


def test_atomic_json_non_posix_branch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_os = v030_handlers.os

    class OSProxy:
        name = "nt"
        path = real_os.path
        O_RDONLY = real_os.O_RDONLY
        O_DIRECTORY = getattr(real_os, "O_DIRECTORY", 0)

        def __getattr__(self, name: str) -> Any:
            return getattr(real_os, name)

    monkeypatch.setattr(v030_handlers, "os", OSProxy())
    target = tmp_path / "windows.json"
    v030_handlers._atomic_write_json(target, {"ok": True}, overwrite=False)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    v030_handlers._atomic_write_json(target, {"ok": False}, overwrite=True)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": False}


def test_archive_remaining_dirfd_edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    tar_path = _simple_tar(tmp_path / "a.tar", [("a.txt", b"x", 0o644)])
    overwrite_dir = tmp_path / "overwrite-ok"
    overwrite_dir.mkdir()
    (overwrite_dir / "a.txt").write_bytes(b"old")
    assert archive.SafeTarExtractor.extract_all(tar_path, overwrite_dir, overwrite=True) == [
        "a.txt"
    ]
    assert (overwrite_dir / "a.txt").read_bytes() == b"x"

    target_root = tmp_path / "root-fail"
    target_root.mkdir()
    real_open = os.open

    def fail_root(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if Path(path) == target_root:
            raise OSError("no dirfd")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(archive.os, "open", fail_root)
    assert archive.SafeTarExtractor.extract_all(tar_path, target_root) == ["a.txt"]
    monkeypatch.setattr(archive.os, "open", real_open)

    existing_dir = tmp_path / "existing-dir"
    existing_dir.mkdir()
    (existing_dir / "sub").mkdir()
    dir_tar = tmp_path / "existing-dir.tar"
    with tarfile.open(dir_tar, "w") as tf:
        info = tarfile.TarInfo("sub")
        info.type = tarfile.DIRTYPE
        tf.addfile(info)
    assert archive.SafeTarExtractor.extract_all(dir_tar, existing_dir) == []


def test_zstd_frame_with_no_member_overlap_is_ignored(tmp_path: Path) -> None:
    import zstandard as zstd

    client = _zst_client(tmp_path)
    archive_item = next(
        item
        for item in client.folders["z"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    url = str(archive_item["link"])
    empty_frame = zstd.ZstdCompressor(level=3).compress(b"")
    client.http_blobs[url] = empty_frame

    def mutate(doc: dict[str, Any]) -> None:
        member = doc["members"]["a.txt"]
        doc["chunks"] = [
            {
                "offset": 0,
                "compressed_size": len(empty_frame),
                "uncompressed_offset": int(member["offset"]) + 1,
                "uncompressed_size": 0,
                "sha256": __import__("hashlib").sha256(b"").hexdigest(),
            }
        ]

    _mutate_zst_index(client, mutate)
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "z", "a.txt", tmp_path / "no-overlap")


def test_tui_remaining_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.cli import tui

    assert tui._human_bytes(5 * 1024**4) == "5.0 TiB"

    class NoToken:
        token = None

    snap = tui.collect_tui_snapshot(NoToken(), local_dir=tmp_path)
    assert snap["quota"] is None

    class NoRoot:
        token = "t"

        def manage(self, action: str) -> dict[str, Any]:
            return {"data": {"rootFolder": None}}

    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda client: {})
    assert tui.collect_tui_snapshot(NoRoot(), local_dir=tmp_path)["remote_target"] is None
    assert "Storage" not in render_tui_snapshot(
        {
            "local_root": ".",
            "local_entries": [],
            "remote_target": None,
            "remote_name": "",
            "remote_entries": [],
            "quota": None,
        }
    )

    base_snapshot = {
        "local_root": ".",
        "local_entries": [],
        "remote_target": "root",
        "remote_name": "root",
        "remote_entries": [
            {"id": "f1", "name": "file", "type": "file", "size": 1},
            {"id": "d1", "name": "folder/", "type": "folder", "size": 0},
        ],
        "quota": None,
    }
    monkeypatch.setattr(tui, "collect_tui_snapshot", lambda *a, **k: base_snapshot)
    monkeypatch.setattr(tui, "render_tui_snapshot", lambda *a, **k: "frame")
    answers = iter(["back", "ls one", "ls two", "back", "cd missing", "cd folder", "q"])
    result = run_interactive_tui(
        object(),
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["steps"] == 7

    answers = iter(["cd folder", "q"])
    result = run_interactive_tui(
        object(),
        remote_target=None,
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["final_target"] == "d1"
