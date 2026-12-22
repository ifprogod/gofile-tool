"""Live upload progress bar for interactive rich runs (presentation only).

Transfers run inside a supervised worker subprocess whose stdout the parent
consumes only after the process exits, so live progress travels over a side
channel: the worker appends event lines to a temporary file (``GFT_EVENTS_FILE``)
while the parent tails it and advances a ``rich.Progress`` bar. Direct
in-process commands feed the same bar without a side channel.

Scope rules keep machine output byte-identical:

- ``--stream-json`` keeps printing JSON Lines on stdout (unchanged contract).
- plain/JSON modes and non-TTY runs record nothing anywhere.
- the bar is cleared before the final envelope renders (``output.emit``).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from argparse import Namespace
from collections.abc import Mapping
from contextlib import suppress
from typing import Any

EVENTS_ENV = "GFT_EVENTS_FILE"

_lock = threading.Lock()
_enabled = False
_console: Any = None
_no_color = False
_progress: Any = None
_files_task: Any = None
_events_path: str | None = None
_stop: threading.Event | None = None
_thread: threading.Thread | None = None
_on_start: Any = None


def configure(args: Namespace | None = None, *, console: Any = None) -> bool:
    """Enable the bar for rich non-streamed TTY runs; disable it otherwise."""
    global _enabled, _console, _no_color
    # `output_mode` already maps --stream-json/--json to "json", so a rich
    # result here means an interactive rich run worth rendering.
    enabled = args is not None and _rich_mode(args) and _isatty()
    with _lock:
        if console is not None:
            _console = console
        # Match the final envelope: --no-color / NO_COLOR apply to the bar too.
        _no_color = bool(getattr(args, "no_color", False)) or bool(os.environ.get("NO_COLOR"))
        if not enabled:
            _stop_progress_locked()
        _enabled = enabled
    return enabled


def _rich_mode(args: Namespace) -> bool:
    from gofile_tool.cli.output import output_mode

    try:
        # Loose arg objects (tests, callers without a full parser namespace)
        # are treated as not-rich instead of crashing the transfer.
        return output_mode(args) == "rich"
    except AttributeError:
        return False


def _isatty() -> bool:
    isatty = getattr(sys.stdout, "isatty", None)
    return bool(isatty()) if callable(isatty) else False


def note_event(event: Mapping[str, Any]) -> None:
    """Advance the bar for one transfer event; no-op when the bar is off."""
    global _files_task
    with _lock:
        if not _enabled:
            return
        kind = event.get("event")
        if kind == "upload_start":
            _start_progress_locked(event)
        elif kind == "file_done":
            _advance_locked(event)


def _start_progress_locked(event: Mapping[str, Any]) -> None:
    global _files_task
    progress = _progress_locked()
    total = event.get("total_files")
    total = total if isinstance(total, int) else None
    detail = event.get("total_bytes")
    fields = {"detail": f"{detail:,} B planned" if isinstance(detail, int) else ""}
    if _files_task is None:
        _files_task = progress.add_task("upload", total=total, **fields)
    else:
        progress.update(_files_task, total=total, **fields)


def _advance_locked(event: Mapping[str, Any]) -> None:
    global _files_task
    progress = _progress_locked()
    if _files_task is None:
        # Events can arrive without upload_start (e.g. replayed files).
        _files_task = progress.add_task("upload", total=None, detail="")
    progress.advance(_files_task, 1)
    name = event.get("file")
    if isinstance(name, str) and name:
        from rich.markup import escape

        # Filenames are user data: escape Rich markup so `[draft].pdf` cannot
        # break (or be altered by) the TextColumn renderer.
        progress.update(_files_task, description=escape(os.path.basename(name)[:48]))


def _progress_locked() -> Any:
    global _progress, _on_start
    if _progress is None:
        from rich.console import Console
        from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn

        _progress = Progress(
            TextColumn("[bold]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TextColumn("{task.fields[detail]}"),
            console=_console if _console is not None else Console(no_color=_no_color),
            transient=True,
        )
        # The supervisor's Status spinner shares this terminal line: hand it a
        # stop hook so it stands down before the bar's first frame (otherwise
        # the two refresh loops alternate and the line flickers).
        hook, _on_start = _on_start, None
        if hook is not None:
            # Presentation only: a failing stop hook must never fail the transfer.
            with suppress(Exception):
                hook()
        _progress.start()
    return _progress


def _stop_progress_locked() -> None:
    global _progress, _files_task
    if _progress is not None:
        _progress.stop()
        _progress = None
        _files_task = None


def stop() -> None:
    """Clear the bar before the final envelope (idempotent)."""
    with _lock:
        _stop_progress_locked()


def begin(
    args: Namespace | None = None,
    *,
    console: Any = None,
    on_start: Any = None,
) -> dict[str, str]:
    """Enable the bar and start the worker side channel (parent process).

    ``on_start`` (if given) runs once, right before the bar's first frame —
    the supervisor uses it to stop its Status spinner so the two never render
    on the same line concurrently.
    """
    global _events_path, _stop, _thread, _on_start
    finish()
    if not configure(args, console=console):
        return {}
    _on_start = on_start
    try:
        descriptor, path = tempfile.mkstemp(prefix="gft-events-", suffix=".jsonl")
        os.close(descriptor)
    except OSError:
        # Presentation only: an unwritable temp dir must never fail a command
        # that does not need the bar (review finding on PR #95).
        return {}
    stop_event = threading.Event()
    thread = threading.Thread(
        target=_tail, args=(path, stop_event), daemon=True, name="gft-progress"
    )
    with _lock:
        _events_path = path
        _stop = stop_event
        _thread = thread
    thread.start()
    return {EVENTS_ENV: path}


def finish() -> None:
    """Drain the side channel and always tear the bar down (idempotent)."""
    global _events_path, _stop, _thread, _on_start
    with _lock:
        thread, stop_event, path = _thread, _stop, _events_path
        _thread = None
        _stop = None
        _events_path = None
        _on_start = None
    if stop_event is not None:
        stop_event.set()
    if thread is not None and thread.ident is not None:
        # `ident is None` means thread.start() never ran (begin() failed
        # between storing state and starting); joining it would raise.
        thread.join(timeout=5)
    if path is not None:
        try:
            os.unlink(path)
        except OSError:
            pass
    # The worker may exit with an error before output.emit() renders the
    # envelope; never leave a live bar behind (review finding on PR #95).
    stop()


def record_event(event: Mapping[str, Any]) -> None:
    """Worker side: append one event line to the parent's side channel."""
    path = os.environ.get(EVENTS_ENV)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=True, default=str) + "\n")
    except OSError:
        pass


def _tail(path: str, stop_event: threading.Event) -> None:
    """Feed note_event from the worker's event file until finish() signals."""
    position = 0
    while True:
        position = _drain(path, position)
        if stop_event.wait(0.05):
            _drain(path, position)
            return


def _drain(path: str, position: int) -> int:
    try:
        with open(path, "rb") as handle:
            handle.seek(position)
            chunk = handle.read()
    except OSError:
        return position
    # Only consume complete lines: the worker may be mid-write, and advancing
    # past a trailing partial line would drop that event forever (PR #95 review).
    last_newline = chunk.rfind(b"\n")
    if last_newline < 0:
        return position
    consumed = last_newline + 1
    for raw in chunk[:consumed].split(b"\n"):
        if not raw.strip():
            continue
        try:
            event = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(event, dict):
            note_event(event)
    return position + consumed
