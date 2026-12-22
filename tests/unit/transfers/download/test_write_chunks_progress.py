"""Whole-file download progress: paced reads and restart rollback (PR #100)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import gofile_tool.telemetry as telemetry_mod
from gofile_tool import telemetry
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.download_worker.http import _write_chunks
from gofile_tool.transfers.limiter import BandwidthLimiter


class _Client:
    """Minimal _DownloadClient for direct _write_chunks calls."""

    deadline = float("inf")
    token = None
    retries = 0
    cancel_event = None

    def __init__(self, rate: float = 0) -> None:
        self.limiter = BandwidthLimiter(rate)

    def remaining(self, end: float) -> float:
        return 1.0


class _Resp:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.sizes: list[int] = []

    def iter_content(self, size: int) -> Any:
        self.sizes.append(size)
        return iter(self._chunks)


def _live() -> int:
    with telemetry_mod._lock:
        return int(telemetry_mod._active["live"])


def test_truncating_restart_rolls_back_discarded_partial(tmp_path: Path) -> None:
    """A restart-from-zero discards the partial bytes an earlier attempt counted."""
    client = _Client()
    with SafeStore(tmp_path, {"name": "file.bin"}) as store:
        segment = ("whole", str(store.path))
        telemetry.begin_session("download", 1000)
        try:
            telemetry.note_chunk(500, segment=segment)  # first attempt's partial
            _write_chunks(client, store, _Resp([b"x" * 10, b"y" * 5]), 0, 15, 15, float("inf"))
            assert _live() == 15  # the discarded 500 left logical progress
        finally:
            telemetry.end_session()


def test_resuming_append_keeps_prior_bytes(tmp_path: Path) -> None:
    """A resumable retry keeps the partial bytes that stay on disk."""
    client = _Client()
    with SafeStore(tmp_path, {"name": "file.bin"}) as store:
        segment = ("whole", str(store.path))
        telemetry.begin_session("download", 1000)
        try:
            telemetry.note_chunk(500, segment=segment)  # kept on disk
            _write_chunks(client, store, _Resp([b"z" * 20]), 500, 520, 520, float("inf"))
            assert _live() == 520
        finally:
            telemetry.end_session()


def test_paced_ceiling_reads_one_slot_per_chunk(tmp_path: Path) -> None:
    """With --limit-rate the stream reads one 64 KiB pacing slot per pull."""
    client = _Client(rate=1_000_000)
    with SafeStore(tmp_path, {"name": "file.bin"}) as store:
        telemetry.begin_session("download", 10)
        try:
            r = _Resp([b"abcdefghij"])
            _write_chunks(client, store, r, 0, 10, 10, float("inf"))
            assert r.sizes == [64 << 10]
            assert _live() == 10
        finally:
            telemetry.end_session()
