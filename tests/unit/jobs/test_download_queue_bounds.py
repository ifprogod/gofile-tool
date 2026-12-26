"""Download queue: the `--jobs` bound, typo rejection, CLI errors, lockless status."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs import download_queue as dq
from gofile_tool.jobs.journal import Journal, job_status


def test_queue_jobs_bound_is_shared_by_run_and_drain(tmp_path: Path, capsys: Any) -> None:
    def call(argv: list[str]) -> tuple[int, dict[str, Any]]:
        code = dq.main(argv)
        return code, json.loads(capsys.readouterr().out)

    code, payload = call(["drain", "--queue-dir", str(tmp_path), "--jobs", "129"])
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_INPUT"
    assert "drain jobs must be 1..128" in payload["error"]["message"]

    code, payload = call(["drain", "--queue-dir", str(tmp_path), "--jobs", "0"])
    assert code == 2
    assert "drain jobs must be 1..128" in payload["error"]["message"]

    code, payload = call(["run", "abc", "--queue-dir", str(tmp_path), "--jobs", "2"])
    assert code == 2
    assert payload["error"]["code"] == "INVALID_INPUT"
    assert "exactly one job" in payload["error"]["message"]

    # Non-execution actions never reach the validator.
    code, payload = call(["list", "--queue-dir", str(tmp_path), "--jobs", "0"])
    assert code == 0
    assert payload["data"] == {"queue_schema_version": 1, "action": "list", "result": []}

    dq._validate_jobs(1)
    dq._validate_jobs(dq.MAX_DRAIN_JOBS)
    for bad in (0, -1, dq.MAX_DRAIN_JOBS + 1, True, 1.5, "4"):
        with pytest.raises(GofileError) as invalid:
            dq._validate_jobs(bad)  # type: ignore[arg-type]
        assert invalid.value.code == "INVALID_INPUT"

    with pytest.raises(GofileError):
        dq.DownloadQueue(tmp_path).drain(SimpleNamespace(token="t"), jobs=0)

    assert f"1..{dq.MAX_DRAIN_JOBS}" in dq.queue_parser().format_help()


def test_download_queue_typos_and_structured_cli_errors(tmp_path, capsys):
    """F009a,b: Error messages have proper spacing, error.message, and structured parse failures."""
    queue = dq.DownloadQueue(tmp_path / "q")
    with pytest.raises(GofileError, match="must be 32 lowercase"):
        queue.status("bad")

    rc = dq.main(["list", "--queue-dir", str(tmp_path / "q"), "--unknown-flag"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2
    assert out["ok"] is False
    assert out["error"]["code"] == "INVALID_INPUT"
    assert "unrecognized arguments" in out["error"]["message"]

    rc2 = dq.main(["list", "--queue-dir", str(tmp_path / "q"), "--auth-mode", "api"])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 2
    assert "require run" in out2["error"]["message"]


def test_job_status_is_lockless_while_writer_holds_journal(tmp_path):
    """F009c: job_status reads atomic snapshots without failing BUSY or creating lock files."""
    with pytest.raises(GofileError, match="existing --job-dir"):
        job_status("")
    sym = tmp_path / "sym_job"
    real = tmp_path / "real_job"
    real.mkdir()
    sym.symlink_to(real, target_is_directory=True)
    with pytest.raises(GofileError, match="existing --job-dir"):
        job_status(sym)

    with Journal(real) as writer:
        writer.write({"version": 1, "files": {"a.bin": {"state": "pending"}}})
        # A concurrent reader succeeds even while the writer holds the exclusive Journal lock.
        snap = job_status(real)
        assert snap["version"] == 1
        assert snap["files"]["a.bin"]["state"] == "pending"


def test_queue_emits_envelope_v1_and_renders_a_terminal_table(tmp_path, capsys, monkeypatch):
    """`gft queue` honours `--json`, keeps envelope v1, and prints a table on a terminal."""
    envelope = {
        "schema_version",
        "ok",
        "command",
        "data",
        "error",
        "warnings",
    }
    rc = dq.main(["list", "--queue-dir", str(tmp_path / "q"), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert set(payload) == envelope
    assert payload["command"] == "queue"
    assert payload["schema_version"] == "1"

    rc = dq.main(["add", "abc12345", "--queue-dir", str(tmp_path / "q"), "--json"])
    added = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert added["data"]["action"] == "add"
    assert added["data"]["result"]["status"] == "queued"

    # Human modes: a table for `list`, key/value lines for other actions, and a
    # one-line diagnostic on stderr for failures.
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    rc = dq.main(["list", "--queue-dir", str(tmp_path / "q")])
    out = capsys.readouterr()
    assert rc == 0
    assert "abc12345" in out.out and "1 job" in out.out

    rc = dq.main(["add", "def67890", "--queue-dir", str(tmp_path / "q")])
    out = capsys.readouterr()
    assert rc == 0
    assert "status: queued" in out.out

    rc = dq.main(["status", "zzz", "--queue-dir", str(tmp_path / "q")])
    out = capsys.readouterr()
    assert rc == 2
    assert out.err.startswith("INVALID_INPUT: ")
    assert out.out == ""

    empty = tmp_path / "empty"
    rc = dq.main(["list", "--queue-dir", str(empty)])
    assert rc == 0
    assert "No queued download jobs." in capsys.readouterr().out


def test_queue_human_renderers_cover_scalar_payloads(tmp_path, capsys, monkeypatch):
    """A non-mapping payload and a job list are both printable without JSON."""
    import io

    from gofile_tool.jobs.download_queue import cli as queue_cli

    stream = io.StringIO()
    queue_cli._render_key_values("queued", stream)
    assert stream.getvalue() == "queued\n"

    stream = io.StringIO()
    queue_cli._render_job_table({"not": "a list"}, stream)
    assert "No queued download jobs." in stream.getvalue()

    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    rc = dq.main(["list", "--queue-dir", str(tmp_path / "absent")])
    assert rc == 0
    assert "No queued download jobs." in capsys.readouterr().out
