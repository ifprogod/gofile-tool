"""Client wrapper methods."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_client_wrapper_methods(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.client import Gofile

    monkeypatch.setattr("gofile_tool.client.pack.pack_inspect", lambda *a, **k: {"m": "inspect"})
    monkeypatch.setattr(
        "gofile_tool.client.pack.archive_extract_member", lambda *a, **k: {"m": "extract"}
    )
    monkeypatch.setattr("gofile_tool.client.repo.repo_snapshots", lambda *a, **k: {"m": "snaps"})
    monkeypatch.setattr("gofile_tool.client.repo.repo_check", lambda *a, **k: {"m": "check"})
    monkeypatch.setattr("gofile_tool.client.jobs.lifecycle_audit", lambda *a, **k: {"m": "audit"})
    monkeypatch.setattr(
        "gofile_tool.client.jobs.lifecycle_keepalive", lambda *a, **k: {"m": "keepalive"}
    )
    monkeypatch.setattr("gofile_tool.client.jobs.lifecycle_heal", lambda *a, **k: {"m": "heal"})
    monkeypatch.setattr("gofile_tool.client.jobs.watch_directory", lambda *a, **k: {"m": "watch"})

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
