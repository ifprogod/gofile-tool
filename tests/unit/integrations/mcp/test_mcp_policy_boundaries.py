"""MCP policy boundaries and download queue summaries."""

import json
from pathlib import Path

import pytest

from gofile_tool import GofileError
from gofile_tool.integrations.mcp import policy
from gofile_tool.jobs import download_queue as dq


def test_mcp_policy_boundaries_and_download_queue_summaries(tmp_path, monkeypatch):
    """MCP journal_summary supports download_queue and enforces exact boundaries."""
    sub = tmp_path / "sub"
    sub.mkdir()
    assert policy.allowed_path(tmp_path, "sub") == sub

    # Exact MAX_JOURNAL boundary check: a journal of exactly MAX_JOURNAL bytes is accepted, one byte
    # more is rejected.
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
