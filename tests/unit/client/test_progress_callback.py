"""The progress callback receives cumulative byte totals from the limiter."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool import Gofile


def test_progress_callback_reports_cumulative_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 2. Progress callback via BandwidthLimiter / Gofile
    progress_events: list[tuple[int, int]] = []
    client = Gofile(
        token="owner-tok",
        auth_mode="api",
        progress_callback=lambda chunk, total: progress_events.append((chunk, total)),
    )
    client.limiter.consume(1024, 1e12)
    client.limiter.consume(2048, 1e12)
    assert progress_events == [(1024, 1024), (2048, 3072)]
