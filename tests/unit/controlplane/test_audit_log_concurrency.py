"""Audit log append: serialization, chain continuity, torn tails, writer locks."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from gofile_tool import controlplane
from gofile_tool.controlplane import AuditLog
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.locks import lock_file


def test_audit_append_rejects_details_that_cannot_be_serialized(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    with pytest.raises(GofileError) as caught:
        log.append("alice", "upload", target={"set"})
    assert caught.value.code == "INVALID_INPUT"
    assert not (tmp_path / "audit.jsonl").exists()


def test_audit_append_continues_the_chain_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path)
    second = AuditLog(path)
    first.append("alice", "one")
    second.append("bob", "two")
    first.append("alice", "three")
    assert AuditLog(path).verify() == {"ok": True, "records": 3, "head": first._last_hash}
    assert [record["actor"] for record in first.tail(10)] == ["alice", "bob", "alice"]


def test_audit_append_reads_the_head_from_a_long_log(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    for index in range(400):
        log.append("alice", "run", index=index, pad="x" * 200)
    assert path.stat().st_size > controlplane._TAIL_WINDOW
    record = AuditLog(path).append("bob", "after")
    assert record["prev"] == log._last_hash
    assert log.verify()["records"] == 401


def test_audit_append_refuses_a_torn_or_malformed_tail(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    good = path.read_text(encoding="utf-8")
    for broken in (good + '{"ts": 1, "act', good + "{bad}\n", good + "[1, 2]\n"):
        path.write_text(broken, encoding="utf-8")
        with pytest.raises(GofileError) as caught:
            log.append("bob", "two")
        assert caught.value.code == "SCHEMA_ERROR"
    path.write_text("\n\n", encoding="utf-8")
    assert log.append("bob", "two")["prev"] == "0" * 64
    assert log.verify()["records"] == 1


def test_audit_append_waits_for_a_busy_writer_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    holder = os.open(log.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        lock_file(holder)
        monkeypatch.setattr(controlplane.audit, "_LOCK_TIMEOUT", 0.05)
        with pytest.raises(GofileError) as caught:
            log.append("alice", "one")
        assert caught.value.code == "BUSY"
        assert not path.exists()
    finally:
        os.close(holder)
    assert log.append("alice", "one")["actor"] == "alice"


def test_audit_append_retries_until_the_lock_is_released(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    holder = os.open(log.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    lock_file(holder)

    def release() -> None:
        # Hold past lock_file's internal transient-retry budget (5 x 20 ms) so
        # the audit writer loop observably retries instead of succeeding on
        # the first flock attempt.
        time.sleep(0.15)
        os.close(holder)

    thread = threading.Thread(target=release)
    thread.start()
    try:
        record = log.append("alice", "one")
    finally:
        thread.join()
    assert record["actor"] == "alice" and log.verify()["ok"]
