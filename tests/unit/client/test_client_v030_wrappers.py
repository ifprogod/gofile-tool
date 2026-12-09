"""Client 0.3.0 wrapper methods: archive, pack, repo, sync, dedup."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_client_v030_wrapper_methods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import gofile_tool.api.dedup as dedup_mod
    import gofile_tool.client as client_mod
    import gofile_tool.transfers.archive as archive_mod
    import gofile_tool.transfers.pack as pack_mod
    import gofile_tool.transfers.repo as repo_mod
    import gofile_tool.transfers.sync as sync_mod

    monkeypatch.setattr(sync_mod.pull, "sync_push", lambda *a, **kw: {"mode": "push"})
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
        _owner = {
            "sync_push": client_mod.sync,
            "sync_pull": client_mod.sync,
            "sync_bidirectional": client_mod.sync,
            "pack_upload": client_mod.pack,
            "pack_download": client_mod.pack,
            "archive_upload": client_mod.pack,
            "archive_download": client_mod.pack,
            "repo_init": client_mod.repo,
            "repo_backup": client_mod.repo,
            "repo_restore": client_mod.repo,
            "dedup_folder": client_mod.repo,
        }.get(_n, client_mod)
        if hasattr(_owner, _n):
            monkeypatch.setattr(_owner, _n, lambda *a, **kw: {"mode": "ok"})
    monkeypatch.setattr(sync_mod.pull, "sync_pull", lambda *a, **kw: {"mode": "pull"})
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
