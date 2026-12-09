"""Offline queue crash boundaries and cooperative process contention; no live provider."""

import json
import os
import stat
import subprocess
import sys
import threading
from contextlib import contextmanager
from queue import Queue
from unittest.mock import Mock

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs import download_queue as q
from gofile_tool.jobs.journal import Journal


def job(tmp_path):
    queue = q.DownloadQueue(tmp_path / "queue")
    state = queue.add("synthetic", str(tmp_path / "output"))
    client = Mock(token="LOCAL_SYNTHETIC_TOKEN", cancel_event=threading.Event())
    client.download.return_value = [{"ok": True}]
    return queue, state["id"], client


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
    monkeypatch.setattr(q.uuid, "uuid4", lambda: SimpleNamespace(hex=target_id))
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


# Parent/child barriers use line-oriented pipes with bounded reads. No sleeps,
# real account/client, fixture server, automatic retries or unbounded child wait.


@contextmanager
def child(script, *args):
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", script, *map(str, args)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        yield process
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=15)


def receive(process):
    channel = Queue()
    reader = threading.Thread(target=lambda: channel.put(process.stdout.readline()), daemon=True)
    reader.start()
    delivered = False
    try:
        line = channel.get(timeout=15)
        delivered = True
        assert line, "Child exited before the expected barrier"
        return json.loads(line)
    finally:
        if not delivered and process.poll() is None:
            process.kill()
        reader.join(timeout=15)
        assert not reader.is_alive()


def send(process, message):
    process.stdin.write(message + "\n")
    process.stdin.flush()


RUNNER = """
import json,sys
from pathlib import Path
from gofile_tool.jobs.download_queue import DownloadQueue
queue=DownloadQueue(sys.argv[1]); identifier=sys.argv[2]
class Client:
    token='LOCAL_SYNTHETIC_TOKEN'
    cancel_event=None
    def download(self,*args,**kwargs):
        with (queue.root/'executions').open('ab') as f: f.write(b'started\\n')
        print(json.dumps({'ready':True}),flush=True)
        assert sys.stdin.readline().strip()=='finish'
        return [{'ok':not self.cancel_event.is_set()}]
print(json.dumps(queue.run(identifier,Client())),flush=True)
"""


@pytest.mark.parametrize("resume", [False, True])
def test_independent_process_runner_lock_and_cancel(tmp_path, resume):
    queue, identifier, client = job(tmp_path)
    loser = """
import json,sys
from gofile_tool.errors import GofileError
from gofile_tool.jobs.download_queue import DownloadQueue
class Client:
    token='LOCAL_SYNTHETIC_TOKEN'
    cancel_event=None
    def download(self,*args,**kwargs): raise AssertionError('second execution')
try: DownloadQueue(sys.argv[1]).run(sys.argv[2],Client(),resume=sys.argv[3]=='True')
except GofileError as error: print(json.dumps({'code':error.code}))
"""
    with child(RUNNER, queue.root, identifier) as process:
        assert receive(process)["ready"]
        result = subprocess.run(
            [sys.executable, "-c", loser, str(queue.root), identifier, str(resume)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert result.returncode == 0 and json.loads(result.stdout) == {"code": "BUSY"}
        assert queue.status(identifier)["status"] == "running"
        assert queue.cancel(identifier)["status"] == "cancel_requested"
        send(process, "finish")
        assert receive(process)["status"] == "cancelled"
        stdout, stderr = process.communicate(timeout=15)
        assert process.returncode == 0 and not stdout and not stderr
    assert (queue.root / "executions").read_bytes() == b"started\n"
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(identifier, client)
    assert queue.run(identifier, client, resume=True)["attempts"] == 2
    assert "LOCAL_SYNTHETIC_TOKEN" not in (queue.root / identifier / "state.part.json").read_text()


def test_killed_runner_releases_lock_requires_explicit_resume(tmp_path):
    queue, identifier, client = job(tmp_path)
    with child(RUNNER, queue.root, identifier) as process:
        assert receive(process)["ready"]
        process.kill()
        process.communicate(timeout=15)
        assert process.returncode != 0
    assert queue.status(identifier)["status"] == "running"
    with pytest.raises(GofileError, match="explicit resume"):
        queue.run(identifier, client)
    client.download.assert_not_called()
    assert queue.run(identifier, client, resume=True)["status"] == "done"
    assert client.download.call_count == 1


def test_enqueue_index_lock_across_processes(tmp_path):
    queue, identifier, _ = job(tmp_path)
    script = """
import json,sys
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.journal import Journal
original=Journal.write
def write(self,state):
    print(json.dumps({'ready':True}),flush=True)
    assert sys.stdin.readline().strip()=='publish'
    original(self,state)
Journal.write=write
print(json.dumps(DownloadQueue(sys.argv[1]).add('synthetic',sys.argv[2])),flush=True)
"""
    with child(script, queue.root, tmp_path / "other-output") as process:
        assert receive(process)["ready"]
        for action in [queue.list, lambda: queue.add("synthetic", str(tmp_path / "third"))]:
            with pytest.raises(GofileError) as error:
                action()
            assert error.value.code == "BUSY"
        assert queue.status(identifier)["status"] == "queued"
        send(process, "publish")
        published = receive(process)
        process.communicate(timeout=15)
        assert process.returncode == 0
    assert {s["id"] for s in queue.list()} == {identifier, published["id"]}


@pytest.mark.parametrize("portable", [False, True])
def test_snapshot_reads_complete_old_or_new_during_publication(tmp_path, portable, monkeypatch):
    from gofile_tool.filesystem import store

    if portable:
        monkeypatch.setattr(store.locks, "ANCHORED", False)
        monkeypatch.setattr(store.store, "ANCHORED", False)
    queue, identifier, client = job(tmp_path)
    script = """
import json,os,sys
from gofile_tool.filesystem import store
from gofile_tool.jobs.download_queue import DownloadQueue
if sys.argv[3]=='True': store.ANCHORED=False
original=os.replace; count=0
def replace(*args,**kwargs):
    global count
    count+=1
    if count==1:
        print(json.dumps({'phase':'old'}),flush=True)
        assert sys.stdin.readline().strip()=='replace'
        original(*args,**kwargs)
        print(json.dumps({'phase':'new'}),flush=True)
        assert sys.stdin.readline().strip()=='die'
        os._exit(37)
    original(*args,**kwargs)
os.replace=replace
class Client:
    token='LOCAL_SYNTHETIC_TOKEN'
    cancel_event=None
    def download(self,*args,**kwargs): raise AssertionError('unexpected execution')
DownloadQueue(sys.argv[1]).run(sys.argv[2],Client())
"""
    with child(script, queue.root, identifier, portable) as process:
        assert receive(process) == {"phase": "old"}
        assert queue.status(identifier)["status"] == "queued"
        send(process, "replace")
        assert receive(process) == {"phase": "new"}
        assert queue.status(identifier)["status"] == "running"
        send(process, "die")
        process.communicate(timeout=15)
        assert process.returncode == 37
    assert queue.run(identifier, client, resume=True)["status"] == "done"


@pytest.mark.parametrize(
    "point,portable",
    [
        (p, portable)
        for p in ["file", "replace-before", "replace-after"]
        for portable in [False, True]
    ]
    + [("directory", False)],
)
def test_process_death_at_initial_running_journal_boundary(tmp_path, point, portable, monkeypatch):
    from gofile_tool.filesystem import store

    if point == "directory" and os.name != "posix":
        pytest.skip("POSIX anchored directory flush only")
    if portable:
        monkeypatch.setattr(store.locks, "ANCHORED", False)
        monkeypatch.setattr(store.store, "ANCHORED", False)
    queue, identifier, client = job(tmp_path)
    script = """
import os,stat,sys
from gofile_tool.filesystem import store
from gofile_tool.jobs.download_queue import DownloadQueue
if sys.argv[4]=='True': store.ANCHORED=False
point=sys.argv[3]; fsync=os.fsync; replace=os.replace
def crash_flush(fd):
    directory=stat.S_ISDIR(os.fstat(fd).st_mode)
    if (point=='file' and not directory) or (point=='directory' and directory): os._exit(37)
    fsync(fd)
def crash_replace(*args,**kwargs):
    if point=='replace-before': os._exit(37)
    replace(*args,**kwargs)
    if point=='replace-after': os._exit(37)
os.fsync=crash_flush; os.replace=crash_replace
class Client:
    token='LOCAL_SYNTHETIC_TOKEN'
    cancel_event=None
    def download(self,*args,**kwargs): raise AssertionError('unexpected execution')
DownloadQueue(sys.argv[1]).run(sys.argv[2],Client())
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(queue.root), identifier, point, str(portable)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 37, result.stderr
    state = queue.status(identifier)
    expected = "running" if point in ("replace-after", "directory") else "queued"
    assert state["status"] == expected
    if expected == "running":
        with pytest.raises(GofileError, match="explicit resume"):
            queue.run(identifier, client)
    assert not (tmp_path / "output").exists()
    client.download.assert_not_called()
    assert queue.run(identifier, client, resume=True)["attempts"] == state["attempts"] + 1


@pytest.mark.parametrize("seed", range(6))
def test_bounded_model_sequences(tmp_path, seed):
    import hashlib
    import random

    queue, identifier, client = job(tmp_path)
    model = {"status": "queued", "attempts": 0, "bound": False, "cancel": False}
    choices = ["status", "list", "cancel", "run", "resume", "fail", "interrupt", "wrong-account"]
    randomizer = random.Random(seed)
    for _ in range(40):
        action = randomizer.choice(choices)
        client.download.side_effect = None
        client.download.return_value = [{"ok": action != "fail"}]
        before_calls = client.download.call_count
        if action == "cancel":
            queue.cancel(identifier)
            if model["status"] != "done":
                model["cancel"] = True
        elif action in ("run", "resume", "fail", "interrupt"):
            resume = action != "run"
            if not resume and model["status"] not in ("queued", "done"):
                with pytest.raises(GofileError):
                    queue.run(identifier, client)
                assert client.download.call_count == before_calls
            elif not resume and model["status"] == "done":
                queue.run(identifier, client)
                assert client.download.call_count == before_calls
            else:
                if resume:
                    model["cancel"] = False
                if model["cancel"]:
                    queue.run(identifier, client, resume=resume)
                    model["status"] = "cancelled"
                    assert client.download.call_count == before_calls
                else:
                    model["attempts"] += 1
                    model["bound"] = True
                    model["status"] = {"fail": "failed", "interrupt": "interrupted"}.get(
                        action, "done"
                    )
                    if action == "interrupt":
                        client.download.side_effect = OSError("synthetic interruption")
                        with pytest.raises(OSError):
                            queue.run(identifier, client, resume=resume)
                    else:
                        queue.run(identifier, client, resume=resume)
                    assert client.download.call_count == before_calls + 1
        elif action == "wrong-account" and model["bound"]:
            before = (queue.root / identifier / "state.part.json").read_bytes()
            client.token = "DIFFERENT_LOCAL_TOKEN"
            with pytest.raises(GofileError) as error:
                queue.run(identifier, client, resume=True)
            assert error.value.code == "AUTH_REQUIRED"
            assert (queue.root / identifier / "state.part.json").read_bytes() == before
            client.token = "LOCAL_SYNTHETIC_TOKEN"
        actual = queue.status(identifier)
        assert (actual["status"], actual["attempts"]) == (model["status"], model["attempts"])
        binding = hashlib.sha256(client.token.encode()).hexdigest() if model["bound"] else None
        assert actual["account_binding"] == binding
        assert queue.list() == [actual]
        assert (queue.root / identifier / "cancel").exists() == model["cancel"]
