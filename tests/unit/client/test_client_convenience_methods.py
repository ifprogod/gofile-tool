"""Client convenience methods."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool import Gofile


def test_client_convenience_methods(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    c = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(c, "manage", lambda op, *a, **k: {"op": op})
    assert c.account() == {"op": "account"}
    assert c.servers() == {"op": "servers"}
    monkeypatch.setattr(
        "gofile_tool.client.content.compute_quota", lambda client: {"account_id": "acc1"}
    )
    assert c.quota() == {"account_id": "acc1"}
    monkeypatch.setattr(
        "gofile_tool.client.reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    assert c.reconcile_job(tmp_path, apply=True) == {"reconciled": True, "applied": True}
