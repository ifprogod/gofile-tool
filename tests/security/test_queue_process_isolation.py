"""Download-queue lock ownership and cancellation across independent processes."""

import json
import subprocess
import sys

import pytest

from gofile_tool import GofileError
from tests.support.download_queue import RUNNER, child, job, receive, send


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
