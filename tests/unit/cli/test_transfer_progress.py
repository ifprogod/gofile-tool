"""Unit tests for the presentation-only transfer progress bar."""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
from argparse import Namespace
from pathlib import Path

import pytest
from rich.console import Console

from gofile_tool.cli import stream_events, transfer_progress


def _args(*, format: str = "rich", stream_json: bool = False) -> Namespace:
    return Namespace(json=False, stream_json=stream_json, format=format)


class _Tty:
    """stdout stand-in that claims to be a terminal and accepts writes."""

    def isatty(self) -> bool:
        return True

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _clean_state():
    yield
    transfer_progress.finish()
    transfer_progress.stop()
    transfer_progress.configure(None)
    transfer_progress._console = None  # injected consoles must not leak across tests
    os.environ.pop(transfer_progress.EVENTS_ENV, None)


def _console() -> Console:
    return Console(file=io.StringIO(), force_terminal=False, width=80)


# --- configure gates -------------------------------------------------------


def test_configure_enables_only_rich_tty(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    assert transfer_progress.configure(_args(), console=_console()) is True
    assert transfer_progress.configure(_args(format="json")) is False
    assert transfer_progress.configure(_args(format="plain")) is False


def test_configure_requires_tty(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert transfer_progress.configure(_args()) is False


def test_configure_enables_on_fake_tty(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    assert transfer_progress.configure(_args(), console=_console()) is True


def test_configure_none_args_disables(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    assert transfer_progress.configure(_args(), console=_console()) is True
    assert transfer_progress.configure(None) is False


def test_configure_disable_tears_down_running_bar(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": 1})
    assert transfer_progress._progress is not None
    transfer_progress.configure(_args(format="json"))
    assert transfer_progress._progress is None


def test_configure_stream_json_maps_to_disabled(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    # output_mode() turns --stream-json into "json", so the bar stays off.
    assert transfer_progress.configure(_args(stream_json=True, format="rich")) is False


# --- note_event lifecycle --------------------------------------------------


def test_note_event_disabled_is_noop():
    assert transfer_progress.note_event({"event": "upload_start"}) is None
    assert transfer_progress._progress is None


def test_note_event_upload_lifecycle(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": 2, "total_bytes": 100})
    progress = transfer_progress._progress
    assert progress.tasks[0].total == 2
    transfer_progress.note_event({"event": "file_done", "file": "/tmp/photos/cat.jpg", "ok": True})
    transfer_progress.note_event({"event": "file_done", "file": "/tmp/photos/dog.png", "ok": True})
    task = progress.tasks[0]
    assert task.completed == 2
    assert task.description == "dog.png"
    # Unrelated events leave the bar untouched.
    transfer_progress.note_event({"event": "upload_done", "links": ["x"]})
    assert progress.tasks[0].completed == 2
    transfer_progress.stop()
    assert transfer_progress._progress is None
    transfer_progress.stop()  # idempotent


def test_note_event_second_upload_start_updates_existing_task(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": 1})
    transfer_progress.note_event({"event": "upload_start", "total_files": 5, "total_bytes": 42})
    task = transfer_progress._progress.tasks[0]
    assert task.total == 5
    assert task.fields["detail"] == "42 B planned"


def test_finish_tolerates_vanished_channel(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    env = transfer_progress.begin(_args(), console=_console())
    path = env[transfer_progress.EVENTS_ENV]
    os.unlink(path)  # external cleanup removed the channel
    time.sleep(0.12)  # the tail's poll hits the vanished file (OSError path)
    transfer_progress.finish()  # the final unlink fails too and is swallowed


def test_note_event_non_int_totals(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": "x"})
    task = transfer_progress._progress.tasks[0]
    assert task.total is None
    assert task.fields["detail"] == ""


def test_note_event_lazy_task_without_start(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "file_done", "file": "a.bin"})
    task = transfer_progress._progress.tasks[0]
    assert task.completed == 1
    assert task.total is None


def test_note_event_ignores_missing_file_name(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "file_done"})
    assert transfer_progress._progress.tasks[0].completed == 1


# --- worker side channel ---------------------------------------------------


def test_record_event_appends_json_line(tmp_path: Path):
    channel = tmp_path / "events.jsonl"
    os.environ[transfer_progress.EVENTS_ENV] = str(channel)
    transfer_progress.record_event({"event": "upload_start", "total_files": 3})
    lines = channel.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0]) == {"event": "upload_start", "total_files": 3}


def test_record_event_without_channel_is_noop(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(transfer_progress.EVENTS_ENV, raising=False)
    transfer_progress.record_event({"event": "upload_start"})  # must not raise
    assert not (tmp_path / "events.jsonl").exists()


def test_record_event_swallows_oserror(monkeypatch, tmp_path: Path):
    # Appending to a directory raises IsADirectoryError (an OSError).
    os.environ[transfer_progress.EVENTS_ENV] = str(tmp_path)
    transfer_progress.record_event({"event": "upload_start"})  # must not raise


def test_begin_returns_channel_and_finish_cleans_up(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    env = transfer_progress.begin(_args(), console=_console())
    path = env[transfer_progress.EVENTS_ENV]
    assert os.path.exists(path)
    assert transfer_progress.begin(_args(format="json")) == {}  # re-begin is safe
    transfer_progress.finish()
    assert not os.path.exists(path)
    transfer_progress.finish()  # idempotent


def test_begin_disabled_returns_empty(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert transfer_progress.begin(_args()) == {}
    transfer_progress.finish()


def test_on_start_hook_runs_once_before_first_frame(monkeypatch):
    """The supervisor's Status-stop hook fires exactly once, when the bar
    first renders (PR #98: spinner and bar must not share the line)."""
    monkeypatch.setattr(sys, "stdout", _Tty())
    calls: list[int] = []
    transfer_progress.begin(_args(), console=_console(), on_start=lambda: calls.append(1))
    transfer_progress.note_event({"event": "upload_start", "total_files": 2, "total_bytes": 100})
    transfer_progress.note_event({"event": "file_done", "file": "a.bin"})
    transfer_progress.finish()
    assert calls == [1]


def test_on_start_absent_is_safe(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.begin(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": 1, "total_bytes": 1})
    transfer_progress.finish()  # must not raise without a hook


def test_begin_disabled_never_keeps_on_start(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    calls: list[int] = []
    assert transfer_progress.begin(_args(format="json"), on_start=lambda: calls.append(1)) == {}
    assert transfer_progress._on_start is None
    transfer_progress.note_event({"event": "upload_start", "total_files": 1, "total_bytes": 1})
    assert calls == []


def test_tail_feeds_events_before_and_after_finish(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(sys, "stdout", _Tty())
    seen: list[str] = []
    monkeypatch.setattr(transfer_progress, "note_event", seen.append)
    env = transfer_progress.begin(_args())
    channel = env[transfer_progress.EVENTS_ENV]
    # Early write: the tail must pick it up while the worker is still running.
    with open(channel, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"event": "file_done", "file": "early"}) + "\n")
    time.sleep(0.15)  # at least one non-blocking poll iteration
    with open(channel, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"event": "file_done", "file": "late"}) + "\n")
        handle.write("not-json\n")  # malformed lines are skipped
        handle.write('["not", "an", "object"]\n')  # non-dict JSON is skipped
        handle.write("\n")  # blank lines are skipped
    with open(channel, "ab") as handle:
        handle.write(b"\xff\n")  # invalid UTF-8 lines are skipped
    transfer_progress.finish()
    assert seen == [
        {"event": "file_done", "file": "early"},
        {"event": "file_done", "file": "late"},
    ]


def test_drain_keeps_partial_line_until_newline(tmp_path: Path, monkeypatch):
    """A half-written event must never be consumed and dropped (PR #95 review)."""
    channel = tmp_path / "events.jsonl"
    channel.write_bytes(b'{"event": "file_done", "file": "x"}')  # no newline yet
    seen: list[dict] = []
    monkeypatch.setattr(transfer_progress, "note_event", seen.append)
    position = transfer_progress._drain(str(channel), 0)
    assert position == 0
    assert seen == []
    with open(channel, "ab") as handle:
        handle.write(b"\n")  # worker finishes the line
    position = transfer_progress._drain(str(channel), position)
    assert position == channel.stat().st_size
    assert seen == [{"event": "file_done", "file": "x"}]
    assert transfer_progress._drain(str(channel), position) == position


def test_finish_always_stops_the_bar(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "upload_start", "total_files": 1})
    assert transfer_progress._progress is not None
    transfer_progress.finish()  # no channel, but the bar must still go away
    assert transfer_progress._progress is None


def test_finish_tolerates_unstarted_thread():
    # Simulate begin() failing between storing state and thread.start().
    transfer_progress._thread = threading.Thread(target=lambda: None)
    transfer_progress.finish()  # must not raise RuntimeError


def test_file_done_escapes_rich_markup_in_filename(monkeypatch):
    from rich.markup import escape

    monkeypatch.setattr(sys, "stdout", _Tty())
    transfer_progress.configure(_args(), console=_console())
    transfer_progress.note_event({"event": "file_done", "file": "/tmp/[final] report.pdf"})
    task = transfer_progress._progress.tasks[0]
    assert task.description == escape("[final] report.pdf")
    assert task.completed == 1


@pytest.mark.parametrize(
    ("no_color", "env_no_color", "expected"),
    [(True, False, True), (False, True, True), (False, False, False)],
)
def test_progress_console_honors_no_color(monkeypatch, no_color, env_no_color, expected):
    monkeypatch.setattr(sys, "stdout", _Tty())
    if env_no_color:
        monkeypatch.setenv("NO_COLOR", "1")
    else:
        monkeypatch.delenv("NO_COLOR", raising=False)
    args = Namespace(json=False, stream_json=False, format="rich", no_color=no_color)
    transfer_progress.configure(args)  # no injected console → default Console
    transfer_progress.note_event({"event": "upload_start", "total_files": 1})
    assert transfer_progress._progress.console.no_color is expected
    transfer_progress.stop()


def test_begin_survives_unwritable_tempdir(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())

    def boom(**_kwargs):
        raise OSError("tmpdir not writable")

    monkeypatch.setattr(transfer_progress.tempfile, "mkstemp", boom)
    assert transfer_progress.begin(_args()) == {}  # command must not fail


# --- emit_event routing ----------------------------------------------------


def test_emit_event_stream_json_prints_stdout(capsys):
    stream_events.emit_event(_args(stream_json=True, format="rich"), {"event": "file_done"})
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["event"] == "file_done"
    assert payload["schema_version"] == "1"


def test_emit_event_loose_args_are_not_rich(monkeypatch):
    # An arg object without parser attributes must not crash the transfer.
    monkeypatch.setattr(sys, "stdout", _Tty())
    os.environ.pop(transfer_progress.EVENTS_ENV, None)
    stream_events.emit_event(object.__new__(Namespace), {"event": "file_done"})
    assert transfer_progress._progress is None


def test_emit_event_none_args_is_noop(capsys):
    stream_events.emit_event(None, {"event": "file_done"})
    assert capsys.readouterr().out == ""


def test_emit_event_worker_writes_side_channel_not_stdout(capsys, tmp_path: Path, monkeypatch):
    channel = tmp_path / "events.jsonl"
    os.environ[transfer_progress.EVENTS_ENV] = str(channel)
    stream_events.emit_event(_args(), {"event": "file_done", "file": "x"})
    assert capsys.readouterr().out == ""
    payload = json.loads(channel.read_text(encoding="utf-8").splitlines()[0])
    assert payload["event"] == "file_done"


def test_emit_event_in_process_rich_feeds_bar(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    os.environ.pop(transfer_progress.EVENTS_ENV, None)
    transfer_progress.configure(console=_console())
    stream_events.emit_event(_args(), {"event": "upload_start", "total_files": 1})
    assert transfer_progress._progress is not None
    stream_events.emit_event(_args(), {"event": "file_done", "file": "a"})
    assert transfer_progress._progress.tasks[0].completed == 1


def test_emit_event_plain_mode_writes_nothing(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Tty())
    os.environ.pop(transfer_progress.EVENTS_ENV, None)
    stream_events.emit_event(_args(format="plain"), {"event": "file_done"})
    assert capsys.readouterr().out == ""
    assert transfer_progress._progress is None
