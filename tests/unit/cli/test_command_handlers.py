"""Command handlers: signing, pack/archive/repo, lifecycle, watch, LFS, serve, TUI."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import command_handlers
from gofile_tool.errors import GofileError


def test_command_handlers_keygen_sign_and_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GFT_PASS", raising=False)
    assert command_handlers._env_secret(None, "--pass") is None
    with pytest.raises(GofileError, match="is not set or empty"):
        command_handlers._env_secret("GFT_PASS", "--pass")

    monkeypatch.setenv("GFT_PASS", "hunter2")
    assert command_handlers._env_secret("GFT_PASS", "--pass") == "hunter2"

    res = command_handlers.run_keygen_command(
        Namespace(
            out=str(tmp_path / "key"),
            passphrase_env="GFT_PASS",
            force=False,
        )
    )
    assert res["ok"] is True
    assert (tmp_path / "key").exists()

    with pytest.raises(GofileError, match="Key output file already exists"):
        command_handlers.run_keygen_command(
            Namespace(
                out=str(tmp_path / "key"),
                passphrase_env=None,
                force=False,
            )
        )

    payload = tmp_path / "data.bin"
    payload.write_text(json.dumps({"hello": "signature"}), encoding="utf-8")
    sig_path = tmp_path / "data.sig"
    from gofile_tool.transfers.signing import generate_ed25519_keypair

    kp = generate_ed25519_keypair()
    priv_hex, pub_hex = kp["private_key"], kp["public_key"]
    monkeypatch.setenv("GFT_SIGN_KEY", priv_hex)
    sig_res = command_handlers.run_sign_command(
        Namespace(
            target=str(payload),
            sign_key_env="GFT_SIGN_KEY",
            passphrase_env=None,
            out=str(sig_path),
        )
    )
    assert sig_res["ok"] is True

    ver_res = command_handlers.run_verify_sig_command(
        Namespace(
            target=str(sig_path),
            verify_pubkey=pub_hex,
        )
    )
    assert ver_res["ok"] is True

    # Invalid signature raises VALIDATION_ERROR.
    sig_path.write_text(json.dumps({"algorithm": "ed25519", "signature": "00" * 64}))
    with pytest.raises(GofileError, match="gft_signature"):
        command_handlers.run_verify_sig_command(
            Namespace(target=str(sig_path), verify_pubkey=pub_hex)
        )


def test_command_handlers_pack_archive_repo_lifecycle_watch_lfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gofile_tool.integrations.git_lfs as lfs_mod
    import gofile_tool.jobs.lifecycle as lc_mod
    import gofile_tool.jobs.watcher as watch_mod
    import gofile_tool.transfers.archive as arch_mod
    import gofile_tool.transfers.pack as pack_mod
    import gofile_tool.transfers.repo as repo_mod

    monkeypatch.setattr(pack_mod, "pack_inspect", lambda c, code, **kw: {"code": code})
    assert command_handlers.run_pack_inspect_command(
        object(),
        Namespace(target="c1", password=None),
        Namespace(code="c1", password=None, passphrase_env=None),
    ) == {"code": "c1"}

    monkeypatch.setattr(arch_mod, "archive_extract_member", lambda c, code, m, d, **kw: {"m": m})
    assert command_handlers.run_archive_extract_command(
        object(),
        Namespace(target="c1", member="a.txt", out=str(tmp_path)),
        None,
    ) == {"m": "a.txt"}

    monkeypatch.setattr(repo_mod, "repo_init", lambda c, f, **kw: {"init": f})
    monkeypatch.setattr(repo_mod, "repo_backup", lambda c, p, f, **kw: {"snap": f})
    monkeypatch.setattr(repo_mod, "repo_snapshots", lambda c, f, **kw: [{"id": "s1"}])
    monkeypatch.setattr(repo_mod, "repo_restore", lambda c, f, s, d, **kw: {"restored": s})

    assert command_handlers.run_repo_command(
        object(), Namespace(repo_action="init", folder_id="f1"), {}
    ) == {"init": "f1"}
    assert command_handlers.run_repo_command(
        object(),
        Namespace(
            repo_action="backup",
            target=str(tmp_path),
            folder_id="f1",
            message="m",
            passphrase_env=None,
            workers=1,
        ),
        {},
    ) == {"snap": "f1"}
    assert command_handlers.run_repo_command(
        object(), Namespace(repo_action="snapshots", folder_id="f1", passphrase_env=None), {}
    ) == [{"id": "s1"}]
    assert command_handlers.run_repo_command(
        object(),
        Namespace(
            repo_action="restore",
            folder_id="f1",
            snapshot="s1",
            out=str(tmp_path),
            passphrase_env=None,
            overwrite=True,
            workers=1,
            verify_mode="none",
        ),
        {},
    ) == {"restored": "latest"}
    with pytest.raises(GofileError, match="Unsupported repo action"):
        command_handlers.run_repo_command(
            object(), Namespace(repo_action="bogus", folder_id="f1"), {}
        )

    monkeypatch.setattr(lc_mod, "lifecycle_audit", lambda c, f, **kw: {"audit": f})
    monkeypatch.setattr(lc_mod, "lifecycle_keepalive", lambda c, f, **kw: {"keepalive": f})
    monkeypatch.setattr(lc_mod, "lifecycle_heal", lambda *a, **kw: {"heal": "t1"})
    assert command_handlers.run_lifecycle_command(
        object(),
        Namespace(
            lifecycle_action="audit",
            target="t1",
            folder_id=None,
            out=None,
            older_than_days=30,
            dry_run=True,
            yes=True,
        ),
    ) == {"audit": "t1"}
    assert command_handlers.run_lifecycle_command(
        object(),
        Namespace(lifecycle_action="keepalive", target="t1", folder_id=None, out=None, yes=True),
    ) == {"keepalive": "t1"}
    assert command_handlers.run_lifecycle_command(
        object(),
        Namespace(
            lifecycle_action="heal",
            target="t1",
            folder_id="f1",
            out=None,
            dry_run=True,
            yes=True,
            workers=1,
        ),
    ) == {"heal": "t1"}
    with pytest.raises(GofileError, match="Unsupported lifecycle action"):
        command_handlers.run_lifecycle_command(
            object(),
            Namespace(lifecycle_action="bogus", target="t1", folder_id=None, out=None, yes=True),
        )

    monkeypatch.setattr(watch_mod, "watch_directory", lambda *a, **kw: {"cycles": 1})
    assert command_handlers.run_watch_command(
        object(),
        Namespace(
            target=str(tmp_path),
            folder_id="f1",
            watch_interval=1.0,
            watch_max_cycles=1,
            watch_delete=False,
            workers=1,
        ),
        {},
    ) == {"cycles": 1}

    monkeypatch.setattr(lfs_mod, "run_git_lfs_agent", lambda *a, **kw: {"uploads": 0, "errors": 0})
    assert (
        command_handlers.run_git_lfs_command(
            object(), Namespace(lfs_mode="transfer", folder_id="f1")
        )["ok"]
        is True
    )


def test_command_handlers_serve_and_tui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import gofile_tool.cli.tui as tui_mod
    import gofile_tool.gateways.s3 as s3_mod
    import gofile_tool.gateways.webdav as dav_mod

    class FakeServer:
        def __init__(self) -> None:
            self.server_address = ("127.0.0.1", 9999)
            self.handled = 0
            self.closed = False

        def handle_request(self) -> None:
            self.handled += 1

        def server_close(self) -> None:
            self.closed = True

        def serve_forever(self) -> None:
            self.served = True

        def shutdown(self) -> None:
            self.stopped = True

    fake_dav = FakeServer()
    fake_s3 = FakeServer()
    monkeypatch.setattr(dav_mod, "create_webdav_gateway", lambda *a, **kw: fake_dav)
    monkeypatch.setattr(s3_mod, "create_s3_gateway", lambda *a, **kw: fake_s3)

    client = Namespace(
        token="tok",
        walk=lambda *a, **kw: [],
        require_owner=lambda *a, **kw: None,
        info=lambda *a, **kw: {"data": {"id": "c1", "name": "root", "children": {}}},
        manage=lambda *a, **kw: {
            "data": {
                "id": "acct",
                "tier": "free",
                "rootFolder": "root1",
                "statsCurrent": {},
                "ipTraffic": {},
            }
        },
    )
    res_bind = command_handlers.run_serve_command(
        client,
        Namespace(
            protocol="webdav",
            target="f1",
            host="127.0.0.1",
            port=0,
            serve_requests=-1,
            serve_user=None,
            serve_password_env=None,
            s3_bucket="b",
            s3_access_key=None,
            s3_secret_key_env=None,
        ),
        None,
    )
    assert res_bind["ok"] is True

    # `--bind-test` is the readable spelling of `--serve-requests -1`.
    res_alias = command_handlers.run_serve_command(
        client,
        Namespace(
            protocol="webdav",
            target="f1",
            host="127.0.0.1",
            port=0,
            serve_requests=0,
            bind_test=True,
            serve_user=None,
            serve_password_env=None,
            s3_bucket="b",
            s3_access_key=None,
            s3_secret_key_env=None,
        ),
        None,
    )
    assert res_alias["ok"] is True and res_alias["dry_run"] is True

    res_n = command_handlers.run_serve_command(
        client,
        Namespace(
            protocol="s3",
            target="f1",
            host="127.0.0.1",
            port=0,
            serve_requests=-1,
            serve_user=None,
            serve_password_env=None,
            s3_bucket="b",
            s3_access_key=None,
            s3_secret_key_env=None,
        ),
        None,
    )
    assert res_n["ok"] is True

    # `--mount` is the rclone-backed mount path: it serves the gateway in a background thread
    # and runs rclone in the foreground, so nothing is copied until a file is read.
    import shutil
    import subprocess as subprocess_mod

    # `run_serve_command` imports the gateway factories from the package namespace, so the
    # mount test patches that binding rather than the submodule one used above.
    import gofile_tool.gateways as gateways_mod

    mount_srv = FakeServer()
    monkeypatch.setattr(gateways_mod, "create_webdav_gateway", lambda *a, **kw: mount_srv)
    # The runner may not have rclone installed; the dry-run plan assumes it does.
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/rclone")
    mount_args: dict[str, Any] = {
        "protocol": "webdav",
        "target": "f1",
        "host": "127.0.0.1",
        "port": 0,
        "serve_requests": 0,
        "serve_user": None,
        "serve_password_env": None,
        "s3_bucket": "b",
        "s3_access_key": None,
        "s3_secret_key_env": None,
        "mount": str(tmp_path),
        "rclone_arg": ["--vfs-cache-mode=full"],
        "dry_run": False,
    }

    plan = command_handlers.run_serve_command(
        client, Namespace(**{**mount_args, "dry_run": True}), None
    )
    assert plan["ok"] is True and plan["dry_run"] is True
    assert plan["mount"] == str(tmp_path)
    assert plan["rclone_path"] == "/usr/bin/rclone"
    assert plan["rclone"][:5] == ["rclone", "mount", ":webdav:", str(tmp_path), "--webdav-url"]

    # Refusals: a protocol rclone cannot mount here, a bounded serve, a relative path, no rclone.
    for override, message in (
        ({"protocol": "http"}, "requires --protocol webdav"),
        ({"serve_requests": 5}, "cannot be combined with --serve-requests"),
        ({"mount": "relative/dir"}, "must be an absolute path"),
        ({"mount": str(tmp_path / "missing")}, "must be an existing real directory"),
    ):
        with pytest.raises(GofileError, match=message):
            command_handlers.run_serve_command(
                client, Namespace(**{**mount_args, **override}), None
            )

    # The plan is readable on a machine without rclone; running it is not.
    monkeypatch.setattr(shutil, "which", lambda name: None)
    plan_without = command_handlers.run_serve_command(
        client, Namespace(**{**mount_args, "dry_run": True}), None
    )
    assert plan_without["ok"] is True and plan_without["rclone_path"] is None
    with pytest.raises(GofileError, match="rclone is required"):
        command_handlers.run_serve_command(client, Namespace(**mount_args), None)

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/rclone")
    calls: list[Any] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess_mod.CompletedProcess[Any]:
        calls.append(argv)
        return subprocess_mod.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess_mod, "run", fake_run)
    mounted = command_handlers.run_serve_command(client, Namespace(**mount_args), None)
    assert mounted["ok"] is True and mounted["rclone_exit"] == 0
    assert mounted["endpoint"].startswith("http://127.0.0.1:")
    assert calls and calls[0][:4] == ["rclone", "mount", ":webdav:", str(tmp_path)]
    assert "--vfs-cache-mode=full" in calls[0]
    assert mount_srv.served is True and mount_srv.stopped is True and mount_srv.closed is True

    monkeypatch.setattr(
        subprocess_mod,
        "run",
        lambda argv, **kw: subprocess_mod.CompletedProcess(argv, 1, "", ""),
    )
    failed = command_handlers.run_serve_command(client, Namespace(**mount_args), None)
    assert failed["ok"] is False and failed["rclone_exit"] == 1

    monkeypatch.setattr(tui_mod, "run_interactive_tui", lambda *a, **kw: {"ok": True})
    assert "local_entries" in command_handlers.run_tui_command(
        client, Namespace(target="c1", no_color=True, json=False, out=".", tui_once=False), None
    )
