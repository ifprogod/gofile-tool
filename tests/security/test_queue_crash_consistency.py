"""Download-queue snapshot atomicity and journal-boundary crash consistency."""

import os
import subprocess
import sys

import pytest

from gofile_tool import GofileError
from tests.support.download_queue import child, job, receive, send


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
