"""A consumer closing stdout must not expose Python flush errors."""

import io
import os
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


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs a full-device node (/dev/full)")
def test_cli_full_disk_reports_a_write_failure_without_a_traceback():
    """A write failure must print one line on stderr and exit 6, not exit 120 with a traceback."""
    with open("/dev/full", "w") as sink:
        process = subprocess.run(
            [sys.executable, "-m", "gofile_tool", "schema", "--json"],
            stdout=sink,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )
    assert process.returncode == 6
    assert process.stderr.startswith("gft: cannot write output: ")
    assert "Traceback" not in process.stderr


@pytest.mark.parametrize("args", [["--help"], ["download", "--help"]])
def test_cli_help_survives_an_ascii_only_console(args):
    """`LC_ALL=C` / a bare Termux console used to turn help output into a UnicodeEncodeError."""
    env = {**os.environ, "PYTHONIOENCODING": "ascii", "LC_ALL": "C", "LANG": "C"}
    process = subprocess.run(
        [sys.executable, "-m", "gofile_tool", *args],
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert process.returncode == 0
    assert process.stderr == b""
    assert b"usage: gft" in process.stdout


class _FullDisk(io.StringIO):
    """stdout stand-in whose flush fails like a full disk."""

    def flush(self) -> None:
        raise OSError(28, "No space left on device")


class _NoReconfigure:
    """stdout stand-in with no `reconfigure`, like a replaced or detached stream."""

    def write(self, _text: str) -> int:
        return 0


class _RefusingReconfigure(io.StringIO):
    """stdout stand-in that raises `ValueError` when asked to change its encoding."""

    def reconfigure(self, **_kwargs: object) -> None:
        raise ValueError("detached stream")


def test_launcher_tolerates_streams_without_reconfigure(monkeypatch):
    from gofile_tool import launcher

    monkeypatch.setattr(sys, "stdout", _NoReconfigure())
    monkeypatch.setattr(sys, "stderr", _NoReconfigure())
    launcher._tolerate_unencodable_output()


def test_launcher_ignores_a_stream_that_refuses_reconfigure(monkeypatch):
    from gofile_tool import launcher

    monkeypatch.setattr(sys, "stdout", _RefusingReconfigure())
    monkeypatch.setattr(sys, "stderr", _RefusingReconfigure())
    launcher._tolerate_unencodable_output()


def test_entrypoint_exits_6_and_names_the_write_failure(monkeypatch):
    from gofile_tool import cli

    errors = io.StringIO()
    monkeypatch.setattr(sys, "stdout", _FullDisk())
    monkeypatch.setattr(sys, "stderr", errors)
    monkeypatch.setattr(cli, "supervised_entrypoint", lambda: None)
    with pytest.raises(SystemExit) as exit_info:
        cli.entrypoint()
    assert exit_info.value.code == 6
    assert errors.getvalue() == "gft: cannot write output: No space left on device\n"


def test_entrypoint_stays_silent_when_stderr_also_fails(monkeypatch):
    from gofile_tool import cli

    monkeypatch.setattr(sys, "stdout", _FullDisk())
    monkeypatch.setattr(sys, "stderr", _FullDisk())
    monkeypatch.setattr(cli, "supervised_entrypoint", lambda: None)
    with pytest.raises(SystemExit) as exit_info:
        cli.entrypoint()
    assert exit_info.value.code == 6
