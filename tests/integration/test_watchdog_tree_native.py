"""Cross-platform process-tree check; Windows results require a native Windows runner."""

import subprocess
import sys
import time

import pytest

from gofile_tool.cli.supervisor import watch


def test_deadline_stops_descendant_without_killing_unrelated_process(tmp_path):
    ready = tmp_path / "child-ready"
    orphan = tmp_path / "orphan-marker"
    child = (
        "import time;from pathlib import Path;"
        f"Path({str(ready)!r}).write_text('ready');"
        f"time.sleep(4);Path({str(orphan)!r}).write_text('orphan')"
    )
    parent = (
        "import subprocess,sys,time;"
        f"subprocess.Popen([sys.executable,'-c',{child!r}]);"
        "time.sleep(30)"
    )
    # This independent process is owned by the test, but not by the worker tree.
    decoy = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            watch([sys.executable, "-c", parent], "", 2.0)
        assert ready.exists(), "the child did not start before the deadline"
        assert decoy.poll() is None, "termination killed an unrelated process"
        # If termination failed, the child has time to write its marker and exit.
        time.sleep(4.3)
        assert not orphan.exists(), "descendant continued after the deadline"
        assert decoy.poll() is None
    finally:
        if decoy.poll() is None:
            decoy.kill()
        decoy.communicate(timeout=10)
