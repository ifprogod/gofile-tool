"""Offline download-queue crash boundaries and durability faults; no live provider."""

import os
import stat
import subprocess
import sys
import uuid

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs import download_queue as q
from gofile_tool.jobs.journal import Journal
from tests.support.download_queue import job


@pytest.mark.parametrize("after_write", [False, True])
def test_unpublished_enqueue_process_death_does_not_poison_index(tmp_path, after_write):
    queue, identifier, _ = job(tmp_path)
    script = f"""
import os
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.journal import Journal
original = Journal.write
def die(self, data):
    if {after_write!r}: original(self, data)
    os._exit(31)
Journal.write = die
DownloadQueue({str(queue.root)!r}).add('synthetic', {str(tmp_path / "other-output")!r})
"""
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=15
    )
    assert result.returncode == 31, result.stderr
    assert [x["id"] for x in queue.list()] == [identifier]
    assert queue.add("synthetic", str(tmp_path / "new-output"))["status"] == "queued"
    assert len(queue.list()) == 2
    assert not (tmp_path / "other-output").exists()


@pytest.mark.parametrize("binding", ["MISSING", "", "not-a-fingerprint", "A" * 64])
def test_malformed_account_binding_rejected_without_execution(tmp_path, binding):
    queue, identifier, client = job(tmp_path)
    with Journal(queue.root / identifier) as journal:
        state = journal.read()
        if binding == "MISSING":
            state.pop("account_binding")
        else:
            state["account_binding"] = binding
        journal.write(state)
    before = (queue.root / identifier / "state.part.json").read_bytes()
    for action in [lambda: queue.status(identifier), lambda: queue.run(identifier, client)]:
        with pytest.raises(GofileError) as error:
            action()
        assert error.value.code == "INVALID_INPUT"
    assert (queue.root / identifier / "state.part.json").read_bytes() == before
    client.download.assert_not_called()


def test_embedded_nul_output_rejected_before_enqueue(tmp_path):
    root = tmp_path / "absent-queue"
    with pytest.raises(GofileError) as error:
        q.DownloadQueue(root).add("synthetic", str(tmp_path / "output") + "\0invalid")
    assert error.value.code == "INVALID_INPUT"
    assert not root.exists()


def test_embedded_nul_persisted_output_rejected(tmp_path):
    queue, identifier, client = job(tmp_path)
    with Journal(queue.root / identifier) as journal:
        state = journal.read()
        state["out"] += "\0invalid"
        journal.write(state)
    with pytest.raises(GofileError) as error:
        queue.run(identifier, client)
    assert error.value.code == "INVALID_INPUT"
    client.download.assert_not_called()


@pytest.mark.parametrize(
    "failure", [GofileError("DEADLINE", "synthetic primary"), KeyboardInterrupt(), SystemExit(7)]
)
def test_interruption_journal_failure_does_not_mask_primary(tmp_path, monkeypatch, failure):
    queue, identifier, client = job(tmp_path)
    previous = client.cancel_event
    original = Journal.write

    def write(self, data):
        if data.get("status") == "interrupted":
            raise OSError("synthetic secondary journal failure")
        original(self, data)

    monkeypatch.setattr(Journal, "write", write)
    client.download.side_effect = failure
    with pytest.raises(type(failure)) as error:
        queue.run(identifier, client)
    assert error.value is failure
    assert client.cancel_event is previous
    assert queue.status(identifier)["status"] == "running"
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(identifier, client)


@pytest.mark.skipif(
    os.name != "posix", reason="POSIX directory fsync observation, not native other OS"
)
def test_cancel_acknowledges_marker_and_directory_flush(tmp_path, monkeypatch):
    queue, identifier, _ = job(tmp_path)
    original = os.fsync
    calls = []

    def fsync(fd):
        calls.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        original(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    assert queue.cancel(identifier)["status"] == "cancel_requested"
    assert calls == [False, True]


def test_portable_cancel_retry_and_explicit_resume(tmp_path, monkeypatch):
    from gofile_tool.filesystem import store

    monkeypatch.setattr(store.locks, "ANCHORED", False)
    monkeypatch.setattr(store.store, "ANCHORED", False)
    queue, identifier, client = job(tmp_path)
    assert queue.cancel(identifier)["status"] == "cancel_requested"
    assert queue.cancel(identifier)["status"] == "cancel_requested"
    assert queue.run(identifier, client)["status"] == "cancelled"
    assert queue.run(identifier, client, resume=True)["status"] == "done"


def test_secondary_gofile_error_does_not_mask_transfer_error(tmp_path, monkeypatch):
    queue, identifier, client = job(tmp_path)
    original = Journal.write
    primary = OSError("synthetic primary")

    def write(self, data):
        if data["status"] == "interrupted":
            raise GofileError("INVALID_INPUT", "synthetic secondary")
        original(self, data)

    monkeypatch.setattr(Journal, "write", write)
    client.download.side_effect = primary
    with pytest.raises(OSError) as error:
        queue.run(identifier, client)
    assert error.value is primary


@pytest.mark.parametrize("kind", ["empty-directory", "file", "committed"])
def test_existing_final_id_never_overwritten(tmp_path, monkeypatch, kind):
    from types import SimpleNamespace

    queue, identifier, _ = job(tmp_path)
    target_id = identifier if kind == "committed" else "e" * 32
    target = queue.root / target_id
    if kind == "empty-directory":
        target.mkdir(mode=0o700)
    elif kind == "file":
        target.write_bytes(b"synthetic-existing")
    before = {
        str(p.relative_to(queue.root)): p.read_bytes() for p in queue.root.rglob("*") if p.is_file()
    }
    monkeypatch.setattr(uuid, "uuid4", lambda: SimpleNamespace(hex=target_id))
    with pytest.raises(GofileError) as error:
        queue.add("synthetic", str(tmp_path / "unused-output"))
    assert error.value.code == "COLLISION"
    assert {
        str(p.relative_to(queue.root)): p.read_bytes() for p in queue.root.rglob("*") if p.is_file()
    } == before
    assert not (queue.root / (".enqueue-" + target_id)).exists()


def test_committed_missing_snapshot_is_not_silently_hidden(tmp_path):
    queue, identifier, client = job(tmp_path)
    (queue.root / identifier / "state.part.json").unlink()
    with pytest.raises(GofileError) as error:
        queue.list()
    assert error.value.code == "NOT_FOUND"
    client.download.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_enqueue_rename_error_leaves_index_readable(tmp_path, monkeypatch, after):
    queue, identifier, _ = job(tmp_path)
    original = os.rename

    def rename(*args, **kwargs):
        if after:
            original(*args, **kwargs)
        raise OSError("synthetic rename failure")

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(OSError):
        queue.add("synthetic", str(tmp_path / "never-transferred"))
    rows = queue.list()
    assert len(rows) == (2 if after else 1)
    assert identifier in {s["id"] for s in rows}
    assert all(s["status"] == "queued" and s["attempts"] == 0 for s in rows)
    assert not (tmp_path / "never-transferred").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX anchored directory fsync injection")
def test_enqueue_parent_flush_failure_is_visible_but_not_executed(tmp_path, monkeypatch):
    queue, _, _ = job(tmp_path)
    root = os.stat(queue.root)
    original = os.fsync

    def fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == (root.st_dev, root.st_ino):
            raise OSError("synthetic parent flush failure")
        original(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(OSError):
        queue.add("synthetic", str(tmp_path / "never-transferred"))
    assert len(queue.list()) == 2
    assert not (tmp_path / "never-transferred").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX anchored directory fsync injection")
def test_cancel_directory_flush_failure_never_acknowledged(tmp_path, monkeypatch):
    queue, identifier, client = job(tmp_path)
    original = os.fsync
    directory = os.stat(queue.root / identifier)

    def fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode) and info.st_ino == directory.st_ino:
            raise OSError("synthetic cancellation flush failure")
        original(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(OSError):
        queue.cancel(identifier)
    monkeypatch.setattr(os, "fsync", original)
    assert queue.run(identifier, client)["status"] == "cancelled"
    client.download.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_repeated_journal_replace_failure_preserves_valid_canonical_state(
    tmp_path, monkeypatch, after
):
    queue, identifier, client = job(tmp_path)
    previous = client.cancel_event
    original = os.replace

    def replace(*args, **kwargs):
        if after:
            original(*args, **kwargs)
        raise OSError("synthetic replace failure")

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError):
        queue.run(identifier, client)
    canonical = queue.status(identifier)
    assert canonical["status"] == ("interrupted" if after else "queued")
    assert client.cancel_event is previous
    client.download.assert_not_called()
    monkeypatch.setattr(os, "replace", original)
    assert queue.run(identifier, client, resume=True)["status"] == "done"
