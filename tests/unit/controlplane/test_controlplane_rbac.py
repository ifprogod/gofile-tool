"""Control plane roles, principals, and the audit log."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool.controlplane import ROLES, AuditLog, ControlPlane
from gofile_tool.errors import GofileError


def test_controlplane_rbac_and_audit(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    audit_path.touch()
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


def test_controlplane_skips_blank_audit_lines(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text("\n")
    assert AuditLog(path).verify()["ok"]
