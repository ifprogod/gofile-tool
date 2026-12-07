import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gofile_tool import __version__
from gofile_tool.cli.supervisor import watch


@pytest.mark.parametrize(
    "block",
    [
        "import time;time.sleep(30)",
        'import socket;s=socket.socket();s.bind(("127.0.0.1",0));s.listen();s.accept()',
    ],
)
def test_hard_deadline_covers_sleep_and_blocking_socket(block):
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        watch([sys.executable, "-c", block], "", 0.2)
    assert time.monotonic() - start < 5


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group proof")
def test_hard_deadline_kills_descendant(tmp_path):
    marker = tmp_path / "should-not-exist"
    child = f'import time;from pathlib import Path;time.sleep(1);Path({str(marker)!r}).write_text("orphan")'
    parent = f'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",{child!r}]);time.sleep(30)'
    with pytest.raises(subprocess.TimeoutExpired):
        watch([sys.executable, "-c", parent], "", 0.2)
    time.sleep(1.1)
    assert not marker.exists()


@pytest.mark.parametrize("cmd", ["gft", "gf", "gofile-tool"])
def test_installed_alias_versions(cmd):
    executable = Path(sys.executable).parent / (cmd + (".exe" if os.name == "nt" else ""))
    r = subprocess.run([str(executable), "--version"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 0 and __version__ in r.stdout


@pytest.mark.parametrize(
    "args",
    [["i"], ["dl", "abc", "--workers", "0"], ["rm", "abc"], ["i", "abc", "--deadline", "nan"]],
)
def test_supervised_json_argument_errors(args):
    r = subprocess.run(
        [sys.executable, "-m", "gofile_tool", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert r.returncode != 0 and not json.loads(r.stdout)["ok"]
    assert "\x1b[" not in r.stdout


def test_deadline_entrypoint_has_one_json_document():
    r = subprocess.run(
        [sys.executable, "-m", "gofile_tool", "doctor", "--deadline", ".001", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    j = json.loads(r.stdout)
    assert r.returncode == 4 and j["error"]["code"] == "DEADLINE"
