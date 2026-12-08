"""Download queue drain succeeds for a job whose output already exists."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.download_queue import main as queue_run_cli


def test_download_queue_drain_succeeds_for_a_finished_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 4. download_queue CLI drain with 0 failures (389->399):
    q_ok_root = tmp_path / "q_ok_root"
    q_ok = DownloadQueue(q_ok_root)
    q_ok_out = tmp_path / "q_ok_out"
    q_ok_out.mkdir(mode=0o700)
    q_ok.add("okcode", q_ok_out)
    monkeypatch.setattr(
        "gofile_tool.Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            cancel_event=None,
            download=lambda *a, **k: [{"file": "f", "ok": True, "size": 1}],
        ),
    )
    assert queue_run_cli(["--queue-dir", str(q_ok_root), "drain"]) == 0
    monkeypatch.undo()
