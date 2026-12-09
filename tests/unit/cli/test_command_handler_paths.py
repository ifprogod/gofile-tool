"""Command handlers: error and convenience paths, atomic JSON, serve, TUI, repo check."""

from __future__ import annotations

import json
import os
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import command_handlers
from gofile_tool.errors import GofileError


def test_command_handler_error_and_convenience_paths(tmp_path: Path) -> None:
    with pytest.raises(GofileError, match="requires --sign-key-env"):
        command_handlers.run_sign_command(
            Namespace(target=str(tmp_path / "missing"), sign_key_env=None, out=None)
        )
    os.environ["KEY"] = "00" * 32
    try:
        with pytest.raises(GofileError, match="Manifest file not found"):
            command_handlers.run_sign_command(
                Namespace(target=str(tmp_path / "missing"), sign_key_env="KEY", out=None)
            )
        list_payload = tmp_path / "list.json"
        list_payload.write_text("[]", encoding="utf-8")
        with pytest.raises(GofileError, match="Manifest root must be a JSON object"):
            command_handlers.run_sign_command(
                Namespace(target=str(list_payload), sign_key_env="KEY", out=None)
            )
        with pytest.raises(GofileError, match="requires --verify-pubkey"):
            command_handlers.run_verify_sig_command(
                Namespace(target=str(list_payload), verify_pubkey=None)
            )
        with pytest.raises(GofileError, match="Manifest file not found"):
            command_handlers.run_verify_sig_command(
                Namespace(target=str(tmp_path / "none"), verify_pubkey="ab")
            )
        with pytest.raises(GofileError, match="Manifest root must be a JSON object"):
            command_handlers.run_verify_sig_command(
                Namespace(target=str(list_payload), verify_pubkey="ab")
            )
        with pytest.raises(GofileError, match="requires --member"):
            command_handlers.run_archive_extract_command(
                object(), Namespace(target="x", member=None, file_name=None, out="."), None
            )
    finally:
        os.environ.pop("KEY", None)

    generated = command_handlers.run_keygen_command(
        Namespace(out=None, key_type="ed25519", force=False, passphrase_env=None)
    )
    assert generated["ok"] is True and generated["algorithm"] == "ed25519"

    with pytest.raises(GofileError, match="requires --folder-id"):
        command_handlers.run_repo_command(
            object(), Namespace(repo_action="snapshots", folder_id=None, target=None), {}
        )
    with pytest.raises(GofileError, match="repo backup requires"):
        command_handlers.run_repo_command(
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
        command_handlers.run_repo_command(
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
        command_handlers.run_lifecycle_command(
            object(), Namespace(lifecycle_action="keepalive", yes=False)
        )
    with pytest.raises(GofileError, match="heal requires"):
        command_handlers.run_lifecycle_command(
            object(), Namespace(lifecycle_action="heal", folder_id=None, target="x", workers=1)
        )
    with pytest.raises(GofileError, match="Unsupported lifecycle action"):
        command_handlers.run_lifecycle_command(object(), Namespace(lifecycle_action="unknown"))
    with pytest.raises(GofileError, match="watch requires"):
        command_handlers.run_watch_command(
            object(), Namespace(folder_id=None, target="x", workers=1), {}
        )
    with pytest.raises(GofileError, match="git-lfs requires"):
        command_handlers.run_git_lfs_command(object(), Namespace(folder_id=None, target=None))


def test_atomic_json_collision_and_race(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dest = tmp_path / "out.json"
    dest.write_text("old", encoding="utf-8")
    with pytest.raises(GofileError) as collision:
        command_handlers._atomic_write_json(dest, {"a": 1}, overwrite=False)
    assert collision.value.code == "COLLISION"

    fresh = tmp_path / "fresh.json"

    def race(*args: Any, **kwargs: Any) -> None:
        raise FileExistsError

    monkeypatch.setattr(os, "link", race)
    with pytest.raises(GofileError) as raced:
        command_handlers._atomic_write_json(fresh, {"a": 1}, overwrite=False)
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
    dry = command_handlers.run_serve_command(
        object(), Namespace(**{**base, "serve_requests": -1}), None
    )
    assert dry["dry_run"] is True and servers[-1].closed is True
    bounded = command_handlers.run_serve_command(
        object(), Namespace(**{**base, "serve_requests": 2}), None
    )
    assert bounded["served_requests"] == 2 and servers[-1].handled == 2
    forever = command_handlers.run_serve_command(
        object(), Namespace(**{**base, "protocol": "webdav", "serve_requests": 0}), None
    )
    assert forever["protocol"] == "webdav" and servers[-1].closed is True
    s3 = command_handlers.run_serve_command(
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
    result = command_handlers.run_tui_command(object(), args, None)
    assert result["rendered"] == "TUI"
    args_json = Namespace(
        json=True, once=True, format="auto", out=str(tmp_path), target=None, no_color=False
    )
    result_json = command_handlers.run_tui_command(object(), args_json, None)
    assert "rendered" not in result_json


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
    assert command_handlers.run_repo_command(object(), Namespace(**base), {}) == {
        "folder": "f",
        "prune": False,
    }
    with pytest.raises(GofileError, match="requires --yes"):
        command_handlers.run_repo_command(object(), Namespace(**{**base, "prune": True}), {})
    assert command_handlers.run_repo_command(
        object(), Namespace(**{**base, "prune": True, "yes": True}), {}
    ) == {"folder": "f", "prune": True}

    lfs = command_handlers.run_git_lfs_command(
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
    assert command_handlers.run_tui_command(object(), args, None)["steps"] == 7


def test_atomic_json_non_posix_branch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_os = os

    class OSProxy:
        name = "nt"
        path = real_os.path
        O_RDONLY = real_os.O_RDONLY
        O_DIRECTORY = getattr(real_os, "O_DIRECTORY", 0)

        def __getattr__(self, name: str) -> Any:
            return getattr(real_os, name)

    monkeypatch.setattr(command_handlers.security, "os", OSProxy())
    target = tmp_path / "windows.json"
    command_handlers._atomic_write_json(target, {"ok": True}, overwrite=False)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    command_handlers._atomic_write_json(target, {"ok": False}, overwrite=True)
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": False}
