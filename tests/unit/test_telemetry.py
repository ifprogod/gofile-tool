"""Transfer activity telemetry: journal, marker, rolling window, and sparkline."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from gofile_tool import telemetry


def _journal() -> Path:
    return telemetry.state_dir() / telemetry.JOURNAL_NAME


def _events() -> list[dict]:
    path = _journal()
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def test_completion_event_lands_in_the_window() -> None:
    telemetry.append_event("download", bytes=1000, duration_ms=50)
    now = time.time()
    activity = telemetry.read_activity(window_s=10.0, now=now)
    assert activity["events"] == 1
    assert activity["retries"] == 0
    assert sum(activity["points"]) == 1000  # completion fallback (no samples yet)
    assert activity["ewma_bps"] > 0


def test_samples_override_completion_fallback() -> None:
    telemetry.append_event("download", bytes=999_999, duration_ms=10)
    telemetry.append_event("sample", bytes=400)
    activity = telemetry.read_activity(window_s=10.0, now=time.time())
    assert sum(activity["points"]) == 400  # live samples win over completions


def test_segment_retries_are_counted() -> None:
    telemetry.append_event("segment_retry", segment=1)
    telemetry.append_event("segment_retry", segment=2)
    telemetry.append_event("download", bytes=10, duration_ms=1)
    activity = telemetry.read_activity(window_s=10.0, now=time.time())
    assert activity["retries"] == 2


def test_events_outside_the_window_are_ignored() -> None:
    old = time.time() - 3600
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    _journal().write_text(
        json.dumps({"t": old, "op": "download", "bytes": 5000}) + "\n", encoding="utf-8"
    )
    activity = telemetry.read_activity(window_s=10.0, now=time.time())
    assert activity["events"] == 0
    assert sum(activity["points"]) == 0


def test_malformed_journal_lines_are_skipped() -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    _journal().write_text(
        "not-json\n[]\n" + json.dumps({"t": time.time(), "op": "download", "bytes": 7}) + "\n",
        encoding="utf-8",
    )
    activity = telemetry.read_activity(window_s=10.0, now=time.time())
    assert activity["events"] == 1
    assert sum(activity["points"]) == 7


def test_session_note_chunk_writes_samples_and_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telemetry, "SAMPLE_INTERVAL_S", 0.0)
    telemetry.begin_session("download", 100)
    telemetry.note_chunk(40)
    marker = telemetry.read_active()
    assert marker is not None
    assert marker["op"] == "download"
    assert marker["total"] == 100
    assert marker["done"] == 40
    assert any(e["op"] == "sample" and e["bytes"] == 40 for e in _events())
    telemetry.end_session()
    assert telemetry.read_active() is None


def test_note_chunk_without_session_is_a_noop() -> None:
    telemetry.note_chunk(12345)
    assert not _journal().exists()
    assert telemetry.read_active() is None


def test_begin_session_accumulates_nested_totals() -> None:
    telemetry.begin_session("download", 60)
    telemetry.begin_session("download", 40)
    monkey_total = telemetry.read_active()  # no marker yet; totals live in the session
    assert monkey_total is None
    # The session total is observable through the next marker write:
    import gofile_tool.telemetry as mod

    with mod._lock:
        assert mod._active["total"] == 100
    telemetry.end_session()


def test_marker_ttl_and_corruption(monkeypatch: pytest.MonkeyPatch) -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    marker = telemetry.state_dir() / telemetry.MARKER_NAME
    marker.write_text(
        json.dumps({"t": time.time() - 120, "op": "download", "total": 10, "done": 5}),
        encoding="utf-8",
    )
    assert telemetry.read_active() is None  # stale marker expired
    marker.write_text("garbage", encoding="utf-8")
    assert telemetry.read_active() is None  # corrupt marker degrades to None
    marker.write_text(
        json.dumps({"t": time.time(), "op": "download", "total": -5, "done": 5}), encoding="utf-8"
    )
    assert telemetry.read_active() is None  # invalid shapes rejected


def test_sparkline_maps_values_to_blocks() -> None:
    assert telemetry.sparkline([]) == ""
    assert telemetry.sparkline([3.0, 3.0, 3.0]) == "▁▁▁"
    rising = telemetry.sparkline([0.0, 1.0, 2.0, 3.0])
    assert len(rising) == 4
    assert rising[0] <= rising[-1]
    assert all(ch in telemetry.SPARK_BLOCKS for ch in rising)


def test_unwritable_state_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    # Point XDG_STATE_HOME at a path whose parent is a regular file: mkdir fails.
    import os

    blocker = telemetry.state_dir().parent  # .../xdg-state (from conftest)
    blocker.mkdir(parents=True, exist_ok=True)
    file_in_the_way = blocker / "not-a-dir"
    file_in_the_way.write_text("x", encoding="utf-8")
    os.environ["XDG_STATE_HOME"] = str(file_in_the_way)
    monkeypatch.setattr(telemetry, "SAMPLE_INTERVAL_S", 0.0)
    try:
        telemetry.append_event("download", bytes=1, duration_ms=1)
        telemetry.begin_session("download", 10)
        telemetry.note_chunk(5)  # sample + marker writes both fail silently
        telemetry.end_session()
    finally:
        os.environ["XDG_STATE_HOME"] = str(blocker)


def test_journal_trims_past_the_budget() -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    pad = "x" * 120
    fat_line = json.dumps({"t": time.time(), "op": "download", "bytes": 1, "pad": pad})
    _journal().write_text((fat_line + "\n") * 600, encoding="utf-8")
    telemetry.append_event("download", bytes=2, duration_ms=1)
    kept = _journal().read_text(encoding="utf-8").splitlines()
    assert len(kept) == telemetry.JOURNAL_MAX_LINES


def test_note_chunk_ignores_non_positive_counts() -> None:
    telemetry.begin_session("download", 10)
    telemetry.note_chunk(0)
    telemetry.note_chunk(-5)
    assert not _journal().exists()
    telemetry.end_session()


def test_blank_and_future_journal_lines_are_ignored() -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    now = time.time()
    _journal().write_text(
        "\n\n"
        + json.dumps({"t": now + 999, "op": "download", "bytes": 12345})
        + "\n"
        + json.dumps({"t": now, "op": "download", "bytes": 5})
        + "\n",
        encoding="utf-8",
    )
    activity = telemetry.read_activity(window_s=10.0, now=now)
    assert activity["events"] == 1
    assert sum(activity["points"]) == 5


def test_invalid_byte_values_do_not_move_the_series() -> None:
    now = time.time()
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    _journal().write_text(
        "\n".join(
            [
                json.dumps({"t": now, "op": "sample", "bytes": 0}),
                json.dumps({"t": now, "op": "sample", "bytes": "lots"}),
                json.dumps({"t": now, "op": "sample"}),
                json.dumps({"t": now, "op": "sample", "bytes": 100}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    activity = telemetry.read_activity(window_s=10.0, now=now)
    assert sum(activity["points"]) == 100


def test_read_activity_rejects_non_positive_windows() -> None:
    activity = telemetry.read_activity(window_s=0.0, now=time.time())
    assert activity == {"points": [], "ewma_bps": 0.0, "retries": 0, "events": 0}


def test_marker_rejects_non_dict_and_bad_field_types() -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    marker = telemetry.state_dir() / telemetry.MARKER_NAME
    now = time.time()
    marker.write_text("[]", encoding="utf-8")
    assert telemetry.read_active() is None  # valid JSON, not an object
    marker.write_text(json.dumps({"t": "yesterday", "total": 5, "done": 1}), encoding="utf-8")
    assert telemetry.read_active() is None  # unparseable timestamp
    marker.write_text(json.dumps({"t": now, "total": 5, "done": "half"}), encoding="utf-8")
    assert telemetry.read_active() is None  # non-integer done


def test_few_but_fat_journal_is_not_trimmed() -> None:
    # Over the byte budget yet under the line budget: append must not trim.
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    fat = json.dumps({"t": time.time(), "op": "download", "bytes": 1, "pad": "y" * 500})
    _journal().write_text((fat + "\n") * 150, encoding="utf-8")
    telemetry.append_event("download", bytes=2, duration_ms=1)
    kept = _journal().read_text(encoding="utf-8").splitlines()
    assert len(kept) == 151


def test_marker_survives_until_the_last_overlapping_session_ends() -> None:
    """Two concurrent transfers: the first finisher must not clear the marker."""
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    telemetry.begin_session("download", 100)
    telemetry.begin_session("download", 50)
    import gofile_tool.telemetry as mod

    with mod._lock:
        assert mod._active["sessions"] == 2
    telemetry.end_session()  # first transfer finishes; the other still runs
    with mod._lock:
        assert mod._active["op"] == "download"
        assert mod._active["total"] == 150
    telemetry.end_session()  # last one out
    with mod._lock:
        assert mod._active["op"] is None
        assert mod._active["sessions"] == 0


def test_rollback_segment_removes_failed_attempt_bytes() -> None:
    import gofile_tool.telemetry as mod

    telemetry.begin_session("download", 1000)
    try:
        telemetry.note_chunk(300, segment=0)
        telemetry.note_chunk(120, segment=1)
        with mod._lock:
            assert mod._active["live"] == 420
            assert mod._seg_bytes == {0: 300, 1: 120}
        telemetry.rollback_segment(0)  # segment 0's attempt failed
        with mod._lock:
            assert mod._active["live"] == 120  # failed bytes leave logical progress
            assert 0 not in mod._seg_bytes
        telemetry.finish_segment(1)  # success: bytes stay, tracking drops
        with mod._lock:
            assert mod._active["live"] == 120
            assert mod._seg_bytes == {}
    finally:
        telemetry.end_session()


def test_rollback_segment_keys_are_file_scoped() -> None:
    """Parallel downloads reuse seg_idx; rollback must not cross files."""
    import gofile_tool.telemetry as mod

    telemetry.begin_session("download", 1000)
    try:
        telemetry.note_chunk(300, segment=("/a/data.bin", 0))
        telemetry.note_chunk(120, segment=("/b/data.bin", 0))
        with mod._lock:
            assert mod._active["live"] == 420
        telemetry.rollback_segment(("/a/data.bin", 0))  # file A's seg 0 failed
        with mod._lock:
            assert mod._active["live"] == 120  # only file A's bytes leave
            assert mod._seg_bytes == {("/b/data.bin", 0): 120}
    finally:
        telemetry.end_session()


def test_rollback_without_session_only_drops_tracking() -> None:
    import gofile_tool.telemetry as mod

    with mod._lock:
        mod._seg_bytes[7] = 999
    telemetry.rollback_segment(7)  # no active session: no crash, no live change
    with mod._lock:
        assert 7 not in mod._seg_bytes
        assert mod._active["live"] == 0


def test_read_activity_keeps_upload_completions_alongside_samples() -> None:
    """Uploads emit no samples; a window with download samples must still show them."""
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    now = time.time()
    lines = [
        json.dumps({"t": now - 1, "op": "sample", "bytes": 500}),
        json.dumps({"t": now - 1, "op": "upload", "bytes": 900, "duration_ms": 2000}),
        json.dumps({"t": now - 1, "op": "download", "bytes": 700}),
    ]
    _journal().write_text("\n".join(lines) + "\n", encoding="utf-8")
    activity = telemetry.read_activity(window_s=10, now=now)
    total_bytes = sum(activity["points"])
    # Sample (500) + upload (900) contribute; the download completion is
    # represented by its sample and must not double-count.
    assert total_bytes == 1400
    assert activity["events"] == 3


def test_completion_duration_spreads_bytes_across_buckets() -> None:
    telemetry.state_dir().mkdir(parents=True, exist_ok=True)
    now = time.time()
    lines = [
        json.dumps({"t": now - 1, "op": "upload", "bytes": 600, "duration_ms": 9000}),
    ]
    _journal().write_text("\n".join(lines) + "\n", encoding="utf-8")
    activity = telemetry.read_activity(window_s=10, now=now)
    non_zero = [p for p in activity["points"] if p > 0]
    # A 9s upload must land in several1s buckets, not one 600 spike.
    assert len(non_zero) >= 2
    assert sum(activity["points"]) == 600
