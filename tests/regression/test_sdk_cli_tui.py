"""Wave 4 tests for top-level SDK exports, client wrappers, CLI handlers, and TUI."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

import gofile_tool
from gofile_tool.cli import v030_handlers
from gofile_tool.errors import GofileError


def test_top_level_lazy_exports() -> None:
    from gofile_tool.async_client import AsyncGofile
    from gofile_tool.authentication.token_pool import TokenPool

    assert gofile_tool.AsyncGofile is AsyncGofile
    assert gofile_tool.TokenPool is TokenPool
    with pytest.raises(AttributeError):
        _ = gofile_tool.nonexistent_export  # type: ignore[attr-defined]


def test_client_v030_wrapper_methods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import gofile_tool.api.dedup as dedup_mod
    import gofile_tool.client as client_mod
    import gofile_tool.transfers.archive as archive_mod
    import gofile_tool.transfers.pack as pack_mod
    import gofile_tool.transfers.repo as repo_mod
    import gofile_tool.transfers.sync as sync_mod

    monkeypatch.setattr(sync_mod, "sync_push", lambda *a, **kw: {"mode": "push"})
    for _n in (
        "sync_push",
        "sync_pull",
        "sync_bidirectional",
        "pack_upload",
        "pack_download",
        "archive_upload",
        "archive_download",
        "repo_init",
        "repo_backup",
        "repo_restore",
        "dedup_folder",
    ):
        if hasattr(client_mod, _n):
            monkeypatch.setattr(client_mod, _n, lambda *a, **kw: {"mode": "ok"})
    monkeypatch.setattr(sync_mod, "sync_pull", lambda *a, **kw: {"mode": "pull"})
    monkeypatch.setattr(sync_mod, "sync_bidirectional", lambda *a, **kw: {"mode": "bi"})
    monkeypatch.setattr(pack_mod, "pack_upload", lambda *a, **kw: {"mode": "pack_up"})
    monkeypatch.setattr(pack_mod, "pack_download", lambda *a, **kw: {"mode": "pack_dn"})
    monkeypatch.setattr(archive_mod, "archive_upload", lambda *a, **kw: {"mode": "arch_up"})
    monkeypatch.setattr(archive_mod, "archive_download", lambda *a, **kw: {"mode": "arch_dn"})
    monkeypatch.setattr(repo_mod, "repo_init", lambda *a, **kw: {"mode": "repo_init"})
    monkeypatch.setattr(repo_mod, "repo_backup", lambda *a, **kw: {"mode": "repo_snap"})
    monkeypatch.setattr(repo_mod, "repo_restore", lambda *a, **kw: {"mode": "repo_rest"})
    monkeypatch.setattr(dedup_mod, "dedup_folder", lambda *a, **kw: {"mode": "dedup"})

    client = client_mod.Gofile(token="tok")
    try:
        assert client.sync_push(tmp_path, "f1") == {"mode": "ok"}
        assert client.sync_pull("f1", tmp_path) == {"mode": "ok"}
        assert client.sync_bidirectional(tmp_path, "f1") == {"mode": "ok"}
        assert client.pack_upload(tmp_path, folder_id="f1") == {"mode": "ok"}
        assert client.pack_download("f1", tmp_path) == {"mode": "ok"}
        assert client.archive_upload(tmp_path, folder_id="f1") == {"mode": "ok"}
        assert client.archive_download("f1", tmp_path) == {"mode": "ok"}
        assert client.repo_init("f1") == {"mode": "ok"}
        assert client.repo_backup(tmp_path, "f1") == {"mode": "ok"}
        assert client.repo_restore("f1", "snap1", tmp_path) == {"mode": "ok"}
        assert client.dedup("f1") == {"mode": "ok"}
    finally:
        client.close()


def test_v030_handlers_keygen_sign_and_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GFT_PASS", raising=False)
    assert v030_handlers._env_secret(None, "--pass") is None
    with pytest.raises(GofileError, match="is not set or empty"):
        v030_handlers._env_secret("GFT_PASS", "--pass")

    monkeypatch.setenv("GFT_PASS", "hunter2")
    assert v030_handlers._env_secret("GFT_PASS", "--pass") == "hunter2"

    res = v030_handlers.run_keygen_command(
        Namespace(
            out=str(tmp_path / "key"),
            passphrase_env="GFT_PASS",
            force=False,
        )
    )
    assert res["ok"] is True
    assert (tmp_path / "key").exists()

    with pytest.raises(GofileError, match="Key output file already exists"):
        v030_handlers.run_keygen_command(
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
    sig_res = v030_handlers.run_sign_command(
        Namespace(
            target=str(payload),
            sign_key_env="GFT_SIGN_KEY",
            passphrase_env=None,
            out=str(sig_path),
        )
    )
    assert sig_res["ok"] is True

    ver_res = v030_handlers.run_verify_sig_command(
        Namespace(
            target=str(sig_path),
            verify_pubkey=pub_hex,
        )
    )
    assert ver_res["ok"] is True

    # Invalid signature raises VALIDATION_ERROR.
    sig_path.write_text(json.dumps({"algorithm": "ed25519", "signature": "00" * 64}))
    with pytest.raises(GofileError, match="gft_signature"):
        v030_handlers.run_verify_sig_command(Namespace(target=str(sig_path), verify_pubkey=pub_hex))


def test_v030_handlers_pack_archive_repo_lifecycle_watch_lfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gofile_tool.integrations.git_lfs as lfs_mod
    import gofile_tool.jobs.lifecycle as lc_mod
    import gofile_tool.jobs.watcher as watch_mod
    import gofile_tool.transfers.archive as arch_mod
    import gofile_tool.transfers.pack as pack_mod
    import gofile_tool.transfers.repo as repo_mod

    monkeypatch.setattr(pack_mod, "pack_inspect", lambda c, code, **kw: {"code": code})
    assert v030_handlers.run_pack_inspect_command(
        object(),
        Namespace(target="c1", password=None),
        Namespace(code="c1", password=None, passphrase_env=None),
    ) == {"code": "c1"}

    monkeypatch.setattr(arch_mod, "archive_extract_member", lambda c, code, m, d, **kw: {"m": m})
    assert v030_handlers.run_archive_extract_command(
        object(),
        Namespace(target="c1", member="a.txt", out=str(tmp_path)),
        None,
    ) == {"m": "a.txt"}

    monkeypatch.setattr(repo_mod, "repo_init", lambda c, f, **kw: {"init": f})
    monkeypatch.setattr(repo_mod, "repo_backup", lambda c, p, f, **kw: {"snap": f})
    monkeypatch.setattr(repo_mod, "repo_snapshots", lambda c, f, **kw: [{"id": "s1"}])
    monkeypatch.setattr(repo_mod, "repo_restore", lambda c, f, s, d, **kw: {"restored": s})

    assert v030_handlers.run_repo_command(
        object(), Namespace(repo_action="init", folder_id="f1"), {}
    ) == {"init": "f1"}
    assert v030_handlers.run_repo_command(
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
    assert v030_handlers.run_repo_command(
        object(), Namespace(repo_action="snapshots", folder_id="f1", passphrase_env=None), {}
    ) == [{"id": "s1"}]
    assert v030_handlers.run_repo_command(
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
        v030_handlers.run_repo_command(object(), Namespace(repo_action="bogus", folder_id="f1"), {})

    monkeypatch.setattr(lc_mod, "lifecycle_audit", lambda c, f, **kw: {"audit": f})
    monkeypatch.setattr(lc_mod, "lifecycle_keepalive", lambda c, f, **kw: {"keepalive": f})
    monkeypatch.setattr(lc_mod, "lifecycle_heal", lambda *a, **kw: {"heal": "t1"})
    assert v030_handlers.run_lifecycle_command(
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
    assert v030_handlers.run_lifecycle_command(
        object(),
        Namespace(lifecycle_action="keepalive", target="t1", folder_id=None, out=None, yes=True),
    ) == {"keepalive": "t1"}
    assert v030_handlers.run_lifecycle_command(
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
        v030_handlers.run_lifecycle_command(
            object(),
            Namespace(lifecycle_action="bogus", target="t1", folder_id=None, out=None, yes=True),
        )

    monkeypatch.setattr(watch_mod, "watch_directory", lambda *a, **kw: {"cycles": 1})
    assert v030_handlers.run_watch_command(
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
        v030_handlers.run_git_lfs_command(object(), Namespace(lfs_mode="transfer", folder_id="f1"))[
            "ok"
        ]
        is True
    )


def test_v030_handlers_serve_and_tui(monkeypatch: pytest.MonkeyPatch) -> None:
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
    res_bind = v030_handlers.run_serve_command(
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

    res_n = v030_handlers.run_serve_command(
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

    monkeypatch.setattr(tui_mod, "run_interactive_tui", lambda *a, **kw: {"ok": True})
    assert "local_entries" in v030_handlers.run_tui_command(
        client, Namespace(target="c1", no_color=True, json=False, out=".", tui_once=False), None
    )


def test_tui_snapshot_render_and_interactive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from gofile_tool.cli import tui

    assert tui._human_bytes(500) == "500 B"
    assert tui._human_bytes(2048) == "2.0 KiB"
    assert tui._human_bytes(5 * 1024 * 1024) == "5.0 MiB"

    class TuiClient:
        token = "tok"

        def manage(self, action: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": "acct1",
                    "tier": "free",
                    "rootFolder": "root1",
                    "statsCurrent": {"storage": 1024, "fileCount": 3, "folderCount": 1},
                    "ipTraffic": {},
                }
            }

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": code,
                    "name": "root",
                    "children": {"f1": {"id": "f1", "name": "a.txt", "type": "file", "size": 1024}},
                }
            }

        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "a.txt", "size": 1024, "_parts": []}]

    snap = tui.collect_tui_snapshot(
        TuiClient(), local_dir=tmp_path, remote_target="root1", password=None
    )
    assert snap["quota"]["account_id"] == "acct1"
    rendered = tui.render_tui_snapshot(snap, no_color=True, width=80)
    assert "Storage: 1.0 KiB" in rendered and "a.txt" in rendered

    res_once = tui.run_interactive_tui(
        TuiClient(),
        local_dir=tmp_path,
        remote_target="root1",
        password=None,
        no_color=True,
        input_fn=lambda _: "q",
        output_fn=lambda _: None,
    )
    assert res_once["ok"] is True
