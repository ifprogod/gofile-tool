"""Control plane principal store: cross-process survival, unusable stores, write failures."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import controlplane
from gofile_tool.controlplane import ControlPlane
from gofile_tool.errors import GofileError


def test_controlplane_principals_survive_a_new_process(tmp_path: Path) -> None:
    audit = tmp_path / "cp.jsonl"
    created = ControlPlane(audit).add_principal("alice", "operator")
    # A second instance (a new CLI process) sees the principal and refuses a duplicate.
    second = ControlPlane(audit)
    with pytest.raises(GofileError) as collision:
        second.add_principal("alice", "viewer")
    assert collision.value.code == "COLLISION"
    principal = second.authenticate(created["token"])
    assert principal.subject == "alice" and principal.role == "operator"
    assert second.run(created["token"], "run:backup", "backup.run")["ok"] is True
    for bad in ("wrong", None):
        with pytest.raises(GofileError) as denied:
            second.authenticate(bad)  # type: ignore[arg-type]
        assert denied.value.code == "AUTH_REQUIRED"
    store = audit.with_suffix(".principals.json")
    assert stat.S_IMODE(store.stat().st_mode) == 0o600
    assert created["token"] not in store.read_text(encoding="utf-8")
    assert second.audit.verify()["records"] == 2


def test_controlplane_rejects_an_unusable_principal_store(tmp_path: Path) -> None:
    audit = tmp_path / "cp.jsonl"
    store = tmp_path / "principals.json"
    plane = ControlPlane(audit, store)
    digest = "0" * 64
    store.write_text(
        json.dumps(
            {
                "version": 1,
                "principals": [{"subject": "a", "role": "viewer", "token_sha256": digest}],
            }
        ),
        encoding="utf-8",
    )
    assert sorted(plane._read_store()) == ["a"]
    for bad in (
        "{not json",
        "[]",
        '{"principals": {}}',
        '{"principals": ["x"]}',
        json.dumps({"principals": [{"subject": "", "role": "viewer", "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": ["viewer"], "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": "root", "token_sha256": digest}]}),
        json.dumps({"principals": [{"subject": "a", "role": "viewer", "token_sha256": "xyz"}]}),
    ):
        store.write_text(bad, encoding="utf-8")
        with pytest.raises(GofileError) as caught:
            plane.add_principal("b", "viewer")
        assert caught.value.code == "SCHEMA_ERROR"

    link = tmp_path / "link.json"
    link.symlink_to(store)
    with pytest.raises(GofileError) as unsafe:
        ControlPlane(audit, link).add_principal("b", "viewer")
    assert unsafe.value.code == "UNSAFE_PATH"
    (tmp_path / "dir.json").mkdir()
    with pytest.raises(GofileError) as unreadable:
        ControlPlane(audit, tmp_path / "dir.json").add_principal("b", "viewer")
    assert unreadable.value.code == "SCHEMA_ERROR"


def test_controlplane_store_write_failures_are_cleaned_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space left on device")

    # The scratch file is created, written and fsynced before the atomic rename.
    monkeypatch.setattr(controlplane.os, "fsync", boom)
    with pytest.raises(GofileError) as no_fsync:
        ControlPlane(tmp_path / "fsync.jsonl").add_principal("alice", "viewer")
    assert no_fsync.value.code == "FILESYSTEM_ERROR"
    assert not (tmp_path / "fsync.jsonl.principals.json").exists()

    store_dir = tmp_path / "store"
    plane = ControlPlane(tmp_path / "cp.jsonl", store_dir / "principals.json")

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no space left on device")

    monkeypatch.setattr(controlplane.tempfile, "mkstemp", boom)
    with pytest.raises(GofileError) as no_space:
        plane.add_principal("alice", "viewer")
    assert no_space.value.code == "FILESYSTEM_ERROR"

    monkeypatch.setattr(controlplane.os, "replace", boom)
    with pytest.raises(GofileError) as no_replace:
        plane.add_principal("alice", "viewer")
    assert no_replace.value.code == "FILESYSTEM_ERROR"
    # Only the lock sidecar remains: the temp file was removed.
    assert [path.name for path in store_dir.iterdir()] == ["principals.json.lock"]

    # A lock file that cannot be created is an operator-visible filesystem error.
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a directory", encoding="utf-8")
    with pytest.raises(GofileError) as no_lock:
        ControlPlane(tmp_path / "cp.jsonl", blocked / "principals.json").add_principal(
            "alice", "viewer"
        )
    assert no_lock.value.code == "FILESYSTEM_ERROR"
