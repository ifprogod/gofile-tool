"""Download-queue test helpers: a queued job with a mock client, and child-process barriers."""

import json
import subprocess
import sys
import threading
from contextlib import contextmanager
from queue import Queue
from unittest.mock import Mock

from gofile_tool.jobs import download_queue as q


def job(tmp_path):
    queue = q.DownloadQueue(tmp_path / "queue")
    state = queue.add("synthetic", str(tmp_path / "output"))
    client = Mock(token="LOCAL_SYNTHETIC_TOKEN", cancel_event=threading.Event())
    client.download.return_value = [{"ok": True}]
    return queue, state["id"], client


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
