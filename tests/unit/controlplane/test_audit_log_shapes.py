"""Audit log rejects wrong shapes and non-serializable details."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool.controlplane import AuditLog
from gofile_tool.errors import GofileError


def test_audit_log_rejects_wrong_shapes(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    for bad in ("[1, 2]", '{"ts": 1, "hash": 5}', '"text"', "null", "{not json"):
        path.write_text('{"hash": "h"}\n' + bad + "\n")
        with pytest.raises(GofileError) as caught:
            AuditLog(path)
        assert caught.value.code == "SCHEMA_ERROR"
        assert "line 2" in str(caught.value)
    path.write_text('{"hash": "h"}\n\n')
    assert [record["hash"] for record in AuditLog(path).tail(5)] == ["h"]


def test_audit_tail_of_missing_log_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "missing.jsonl"
    log = AuditLog(path)
    assert not path.exists()
    assert log.tail() == []
    assert not path.exists()


def test_audit_append_rejects_non_serializable_details(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    record = log.append("alice", "run", count=1)
    assert record["hash"] and path.read_text().count("\n") == 1

    cyclic: dict[str, Any] = {}
    cyclic["self"] = cyclic
    for bad in (object(), cyclic):
        with pytest.raises(GofileError) as caught:
            log.append("alice", "run", payload=bad)
        assert caught.value.code == "INVALID_INPUT"
    # Nothing partial was written and the chain still verifies.
    assert path.read_text().count("\n") == 1
    assert log.verify()["ok"] is True and log.verify()["records"] == 1
    assert [entry["actor"] for entry in log.tail(10)] == ["alice"]
