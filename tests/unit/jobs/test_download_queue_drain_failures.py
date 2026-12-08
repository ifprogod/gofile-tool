"""Download queue drain reports a failed job with a non-zero exit code."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool import GofileError
from gofile_tool.jobs.download_queue import DownloadQueue
from gofile_tool.jobs.download_queue import main as queue_run_cli


def test_download_queue_drain_reports_a_failed_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # download_queue.py: invalid jobs + CLI drain partial failure:
    q = DownloadQueue(tmp_path / "qroot")
    with pytest.raises(GofileError):
        q.drain(SimpleNamespace(), jobs=0)
    out_dl = tmp_path / "qout"
    out_dl.mkdir(mode=0o700)
    q.add("badcode", out_dl)
    monkeypatch.setattr(
        "gofile_tool.Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            cancel_event=None,
            download=lambda *a, **k: [
                {"file": "f", "ok": False, "error": {"code": "NETWORK_ERROR"}}
            ],
        ),
    )
    assert queue_run_cli(["--queue-dir", str(tmp_path / "qroot"), "drain"]) == 5
