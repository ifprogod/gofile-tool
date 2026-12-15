"""Control-plane audit log and principal store: reader tolerance, rollback, real processes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import controlplane
from gofile_tool.controlplane import AuditLog, ControlPlane
from gofile_tool.errors import GofileError

# --------------------------------------------------------------------------------------
# controlplane/__init__.py: readers, writers, and principal rollback
# --------------------------------------------------------------------------------------


def _two_record_log(tmp_path: Path) -> Path:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    log.append("bob", "two")
    return path


def test_audit_readers_ignore_a_final_fragment_that_is_still_being_written(tmp_path: Path) -> None:
    """A reader must not report a schema error for a record another process is still writing."""
    path = _two_record_log(tmp_path)
    good = path.read_bytes()
    # A fragment cut inside a multi-byte character is a decode error, not a JSON error.
    for fragment in (b'{"ts": 1, "act', b'{"actor": "\xe1\xbb', b"["):
        path.write_bytes(good + fragment)
        assert AuditLog(path).verify()["records"] == 2
        assert [record["actor"] for record in AuditLog(path).tail(10)] == ["alice", "bob"]
        # Writers stay fail-closed: they refuse to extend a log they cannot fully parse.
        with pytest.raises(GofileError) as caught:
            AuditLog(path).append("carol", "three")
        assert caught.value.code == "SCHEMA_ERROR"

    # A complete but malformed line is a real defect and is still reported to readers.
    path.write_bytes(good + b"{bad}\n")
    with pytest.raises(GofileError) as complete:
        AuditLog(path).verify()
    assert complete.value.code == "SCHEMA_ERROR"


def test_audit_append_terminates_a_record_that_lost_its_newline(tmp_path: Path) -> None:
    """A crash between a record body and its newline must not make the next append corrupt."""
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    first = log.append("alice", "one")
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    second = log.append("bob", "two")
    assert second["prev"] == first["hash"]
    assert path.read_text(encoding="utf-8").count("\n") == 2
    assert log.verify() == {"ok": True, "records": 2, "head": second["hash"]}


def test_audit_constructor_tolerates_only_an_in_flight_fragment(tmp_path: Path) -> None:
    """Opening a log still rejects a malformed complete line, but not a fragment being written."""
    path = tmp_path / "audit.jsonl"
    path.write_text('{"hash": "x"}\nnot json\n', encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        AuditLog(path)
    assert caught.value.code == "SCHEMA_ERROR" and "line 2" in str(caught.value)

    path.write_bytes(b'{"hash": "x"}\n{"ts": 1, "act')
    log = AuditLog(path)
    assert log._last_hash == "x"
    with pytest.raises(GofileError) as refused:
        log.append("alice", "one")
    assert refused.value.code == "SCHEMA_ERROR"


def test_audit_verify_fails_closed_if_log_disappears_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text('{"hash": "h"}\n', encoding="utf-8")
    real_open = open

    def vanishing(file: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(file) == path:
            raise FileNotFoundError(str(path))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(controlplane.audit, "open", vanishing, raising=False)
    with pytest.raises(GofileError) as error:
        AuditLog(path).verify()
    assert error.value.code == "NOT_FOUND"


def test_audit_filesystem_failures_are_reported_as_gofile_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable = tmp_path / "dir.jsonl"
    unreadable.mkdir()
    with pytest.raises(GofileError) as read_error:
        AuditLog(unreadable).verify()
    assert read_error.value.code == "FILESYSTEM_ERROR"

    # A log that opens and then becomes unreadable fails in the head read of the append.
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    path.unlink()
    path.mkdir()
    with pytest.raises(GofileError) as head_error:
        log.append("bob", "two")
    assert head_error.value.code == "FILESYSTEM_ERROR"
    path.rmdir()

    log = AuditLog(path)
    log.append("alice", "one")
    # The head read succeeds and the write itself fails (no space, read-only file system).
    monkeypatch.setattr(controlplane.os, "fsync", _raise_oserror)
    with pytest.raises(GofileError) as write_error:
        log.append("bob", "two")
    assert write_error.value.code == "FILESYSTEM_ERROR"
    # The bytes reached the file before the durability step failed, so the chain stays valid.
    assert log.verify()["ok"] is True


def _raise_oserror(*args: Any, **kwargs: Any) -> Any:
    raise OSError("no space left on device")


def test_controlplane_rolls_back_a_principal_when_the_audit_append_fails(tmp_path: Path) -> None:
    """A principal whose token was never handed out must not stay behind."""
    audit = tmp_path / "cp.jsonl"
    audit.write_text('{"ts": 1, "act', encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        ControlPlane(audit).add_principal("alice", "viewer")
    assert caught.value.code == "SCHEMA_ERROR"
    assert ControlPlane(audit)._read_store() == {}

    # Once the log is repaired the same command works and the token authenticates.
    audit.write_text("", encoding="utf-8")
    created = ControlPlane(audit).add_principal("alice", "viewer")
    assert ControlPlane(audit).authenticate(created["token"]).role == "viewer"
    assert [record["action"] for record in AuditLog(audit).tail(10)] == ["principal.create"]


def test_controlplane_reports_the_original_error_when_the_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit = tmp_path / "cp.jsonl"
    audit.write_text('{"ts": 1, "act', encoding="utf-8")
    plane = ControlPlane(audit)
    real_write = ControlPlane._write_store
    calls = {"count": 0}

    def flaky(self: ControlPlane, principals: Any) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise GofileError("FILESYSTEM_ERROR", "disk full")
        real_write(self, principals)

    monkeypatch.setattr(ControlPlane, "_write_store", flaky)
    with pytest.raises(GofileError) as caught:
        plane.add_principal("alice", "viewer")
    # The audit reason wins over the rollback failure, and the undo was attempted.
    assert caught.value.code == "SCHEMA_ERROR"
    assert calls["count"] == 2
    assert list(plane._read_store()) == ["alice"]


# --------------------------------------------------------------------------------------
# controlplane/__init__.py: real processes
# --------------------------------------------------------------------------------------

_WORKER = r"""
import json
import sys

from gofile_tool.controlplane import AuditLog, ControlPlane
from gofile_tool.errors import GofileError

mode, path = sys.argv[1], sys.argv[2]
if mode == "append":
    log = AuditLog(path)
    for index in range(int(sys.argv[4])):
        log.append(sys.argv[3], "stress", index=index, pad="x" * 16384)
elif mode == "add":
    try:
        created = ControlPlane(path).add_principal(sys.argv[3], "viewer")
    except GofileError as exc:
        print(json.dumps({"ok": False, "code": exc.code}))
    else:
        print(json.dumps({"ok": True, **created}))
"""


def _spawn(mode: str, path: Path, *args: str) -> subprocess.Popen[str]:
    env = dict(os.environ)
    # Import the same package the test imports, whatever the working directory is.
    source_root = str(Path(controlplane.__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [source_root, env.get("PYTHONPATH")]))
    return subprocess.Popen(
        [sys.executable, "-c", _WORKER, mode, str(path), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def _finish(processes: list[subprocess.Popen[str]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for process in processes:
        out, err = process.communicate(timeout=120)
        assert process.returncode == 0, err
        if out.strip():
            results.append(json.loads(out))
    return results


def test_audit_append_keeps_one_chain_across_real_processes(tmp_path: Path) -> None:
    """Four writers and a concurrent reader: one unbroken chain, no lost or duplicated record."""
    path = tmp_path / "audit.jsonl"
    path.touch()
    writers = [_spawn("append", path, f"writer{index}", "25") for index in range(4)]

    reader_errors: list[BaseException] = []
    stop = threading.Event()

    def read() -> None:
        while not stop.is_set():
            try:
                AuditLog(path).verify()
                AuditLog(path).tail(5)
            except BaseException as exc:  # pragma: no cover - only a regression reaches this
                reader_errors.append(exc)
                return
            time.sleep(0.002)

    reader = threading.Thread(target=read)
    reader.start()
    try:
        _finish(writers)
    finally:
        stop.set()
        reader.join(timeout=30)
    assert reader_errors == []

    log = AuditLog(path)
    assert log.verify() == {"ok": True, "records": 100, "head": log.tail(1)[0]["hash"]}
    seen = sorted((record["actor"], record["details"]["index"]) for record in log.tail(1000))
    assert seen == sorted((f"writer{index}", step) for index in range(4) for step in range(25))


def test_controlplane_add_principal_race_for_one_subject(tmp_path: Path) -> None:
    """Only one process may create a subject, and the loser must see COLLISION, not a duplicate."""
    path = tmp_path / "cp.jsonl"
    processes = [_spawn("add", path, "alice") for _ in range(4)]
    results = _finish(processes)
    assert sorted(result["ok"] for result in results) == [False, False, False, True]
    assert {result["code"] for result in results if not result["ok"]} == {"COLLISION"}

    plane = ControlPlane(path)
    principals = plane._read_store()
    assert list(principals) == ["alice"] and principals["alice"].role == "viewer"
    winner = next(result for result in results if result["ok"])
    assert plane.authenticate(winner["token"]).subject == "alice"
    assert [record["action"] for record in plane.audit.tail(10)] == ["principal.create"]


def test_controlplane_add_principal_keeps_every_distinct_subject(tmp_path: Path) -> None:
    """Concurrent creators of different subjects must not lose each other's store update."""
    path = tmp_path / "cp.jsonl"
    subjects = [f"user{index}" for index in range(4)]
    results = _finish([_spawn("add", path, subject) for subject in subjects])
    assert all(result["ok"] for result in results)

    plane = ControlPlane(path)
    assert sorted(plane._read_store()) == subjects
    assert sorted(plane.authenticate(result["token"]).subject for result in results) == subjects
    assert len(plane.audit.tail(10)) == 4
