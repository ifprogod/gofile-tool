"""Regression tests for download_queue CLI/typos, lockless job_status, MCP queue status, and lazy package import."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import gofile_tool
from gofile_tool import GofileError
from gofile_tool.integrations.mcp import policy
from gofile_tool.jobs import download_queue as dq
from gofile_tool.jobs.journal import Journal, job_status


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
        # Concurrent reader succeeds even while writer holds exclusive Journal lock!
        snap = job_status(real)
        assert snap["version"] == 1
        assert snap["files"]["a.bin"]["state"] == "pending"


def test_mcp_policy_boundaries_and_download_queue_summaries(tmp_path, monkeypatch):
    """F009d & F014: MCP journal_summary supports download_queue and kills exact boundary mutants."""
    sub = tmp_path / "sub"
    sub.mkdir()
    assert policy.allowed_path(tmp_path, "sub") == sub

    # Exact MAX_JOURNAL boundary check (kills Gt -> GtE and Gt -> LtE mutants!)
    state_file = sub / "state.part.json"
    valid_payload = json.dumps({"version": 1, "files": {}}).encode("utf-8")
    monkeypatch.setattr(policy, "MAX_JOURNAL", len(valid_payload))
    state_file.write_bytes(valid_payload)
    assert policy.journal_summary(sub)["total"] == 0

    oversized_payload = json.dumps({"version": 1, "files": {"a": {"state": "done"}}}).encode(
        "utf-8"
    )
    state_file.write_bytes(oversized_payload)
    with pytest.raises(GofileError, match="exceeds size limit"):
        policy.journal_summary(sub)
    monkeypatch.undo()

    # DownloadQueue root & single-job summaries
    qroot = tmp_path / "dl_queue"
    queue = dq.DownloadQueue(qroot)
    job = queue.add("fixture1", str(tmp_path / "out"))
    root_summary = policy.journal_summary(qroot)
    assert root_summary == {
        "version": 1,
        "total": 1,
        "completed": 0,
        "pending": 1,
        "uncertain_mutation": False,
    }
    single_summary = policy.journal_summary(qroot / job["id"])
    assert single_summary == root_summary

    # Empty hex dir without state.part.json (sorts first before job['id'])
    missing_job = qroot / ("0" * 32)
    missing_job.mkdir()
    with pytest.raises(GofileError, match="No job journal found"):
        policy.journal_summary(qroot)
    missing_job.rmdir()

    # Invalid download-queue status in snapshot
    (qroot / job["id"] / "state.part.json").write_text(
        json.dumps({"version": 1, "kind": "download-queue", "status": "bogus"}),
        encoding="utf-8",
    )
    with pytest.raises(GofileError, match="Invalid job snapshot"):
        policy.journal_summary(qroot / job["id"])

    # > MAX_SUMMARY_JOBS (1_000_000) queue job directories rejected with early stop
    assert policy.MAX_SUMMARY_JOBS == 1_000_000
    monkeypatch.setattr(policy, "MAX_SUMMARY_JOBS", 500)
    many_root = tmp_path / "many_q"
    many_root.mkdir()
    monkeypatch.setattr(
        Path,
        "iterdir",
        lambda self: (many_root / f"{i:032x}" for i in range(502)),
    )
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    monkeypatch.setattr(Path, "is_dir", lambda self: True)
    with pytest.raises(GofileError, match="exceeds size limit"):
        policy.journal_summary(many_root)


def test_lazy_top_level_gofile_import():
    """Wave 3: Importing gofile_tool.cli does not eagerly import requests/Gofile."""
    import gofile_tool.cli as cli_pkg

    assert hasattr(gofile_tool, "Gofile")
    assert hasattr(cli_pkg, "main") and hasattr(cli_pkg, "save_token")
    with pytest.raises(AttributeError):
        _ = gofile_tool.NonExistentAttribute  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        _ = cli_pkg.NonExistentAttribute  # type: ignore[attr-defined]

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, gofile_tool.cli; print('requests' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "False"
