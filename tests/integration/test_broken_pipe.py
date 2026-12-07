"""A consumer closing stdout must not expose Python flush errors."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize("args", [["schema", "--json"], ["--help"], ["--version"]])
def test_cli_closed_output_pipe_is_quiet(args):
    process = subprocess.Popen(
        [sys.executable, "-m", "gofile_tool", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    process.stdout.close()
    stderr = process.stderr.read()
    assert process.wait(timeout=10) == 141
    assert stderr == ""
