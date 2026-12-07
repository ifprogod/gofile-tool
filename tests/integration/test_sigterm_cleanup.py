"""POSIX supervisor cancellation must not leave its worker alive."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "linux", reason="Linux /proc SIGTERM process-group proof")
def test_sigterm_reaps_watch_worker(tmp_path):
    pid_file = tmp_path / "worker.pid"
    worker = (
        "import os,time;from pathlib import Path;"
        f"p=Path({str(pid_file)!r});tmp=p.with_suffix('.tmp');"
        "tmp.write_text(str(os.getpid()));tmp.replace(p);time.sleep(60)"
    )
    parent = (
        "import sys;from gofile_tool.cli.supervisor import watch;"
        f"watch([sys.executable,'-c',{worker!r}], '', 30)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", parent], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    pid = None
    try:
        deadline = time.monotonic() + 10
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert pid_file.exists(), "worker never started"
        pid = int(pid_file.read_text())
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=10)
        # A reaped child no longer has a proc entry; don't accept an orphan/zombie.
        assert not Path(f"/proc/{pid}").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=5)
        if pid is not None and Path(f"/proc/{pid}").exists():
            os.kill(pid, signal.SIGKILL)
