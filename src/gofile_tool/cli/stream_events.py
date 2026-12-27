"""JSON Lines progress events for ``--stream-json`` (additive machine output).

Events are emitted on stdout while the command runs; the final envelope (the same
document ``--json`` prints) stays the last line, so a consumer can stream ``file_done``
records and still parse the summary with the existing envelope parser.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

_LOCK = threading.Lock()


def emit_event(args: Any, event: Mapping[str, Any]) -> None:
    """Print one progress event when `args` enables ``--stream-json``.

    Otherwise nothing reaches stdout: the event only feeds the presentation
    layer (the rich progress bar via ``transfer_progress``), so plain/JSON
    envelopes stay byte-identical.
    """
    if args is None:
        return
    if getattr(args, "stream_json", False):
        payload: dict[str, Any] = {"schema_version": "1"}
        payload.update(event)
        line = json.dumps(payload, ensure_ascii=True, default=str)
        with _LOCK:
            print(line, flush=True)
        return
    from gofile_tool.cli import transfer_progress

    if os.environ.get(transfer_progress.EVENTS_ENV):
        # Supervised worker: stdout is buffered until exit; live progress
        # travels over the side channel the parent tails.
        transfer_progress.record_event(event)
        return
    transfer_progress.configure(args)
    transfer_progress.note_event(event)


#: Commands that run long enough for a caller to want live progress. They reach the extended
#: dispatcher (`cli/extended_commands`), which wraps them so every one of them emits
#: ``command_start`` before any network call and ``command_done`` (with ``ok`` and ``elapsed_ms``)
#: after the last one, plus one ``item_done`` record per finished item when the result carries a
#: per-item list.
LONG_COMMANDS = frozenset(
    {
        "archive-download",
        "archive-upload",
        "batch",
        "backup-drill",
        "backup-run",
        "dedup",
        "lifecycle",
        "pack-download",
        "pack-heal",
        "pack-upload",
        "repo",
        "stream-download",
        "stream-upload",
        "sync",
        "verify",
    }
)

#: Result keys that name per-item records, most specific first. The first list found is streamed.
_ITEM_KEYS = (
    "pushed",
    "pulled",
    "uploaded",
    "downloaded",
    "groups",
    "parts",
    "files",
    "items",
    "results",
)


def streamed(args: Any, command: str | None) -> bool:
    """Return whether `command` should emit progress events for this invocation."""
    if command not in LONG_COMMANDS:
        return False
    return bool(args is not None and getattr(args, "stream_json", False))


@contextmanager
def command_events(args: Any, command: str) -> Iterator[None]:
    """Emit ``command_start``/``command_done`` around a long-running command.

    A failure still emits ``command_done`` with ``ok: false`` before the exception continues to
    the envelope, so a streaming consumer never sees a start without an end.
    """
    if not streamed(args, command):
        yield
        return
    started = time.monotonic()
    emit_event(args, {"event": "command_start", "command": command})
    try:
        yield
    except BaseException:
        emit_event(
            args,
            {
                "event": "command_done",
                "command": command,
                "ok": False,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            },
        )
        raise
    emit_event(
        args,
        {
            "event": "command_done",
            "command": command,
            "ok": True,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        },
    )


def emit_item_events(args: Any, command: str, result: Any) -> None:
    """Emit one ``item_done`` per finished item the command reported.

    The command's own result already contains the per-item rows; streaming them keeps
    ``--stream-json`` useful for commands whose transfers happen inside a library call that reports
    no per-file callback yet. Records stay additive: only identity/progress fields are copied.
    """
    if not streamed(args, command) or not isinstance(result, Mapping):
        return
    for key in _ITEM_KEYS:
        rows = result.get(key)
        if isinstance(rows, list) and rows:
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                event: dict[str, Any] = {"event": "item_done", "command": command, "kind": key}
                for field in ("path", "file", "name", "ok", "skipped", "size", "bytes", "state"):
                    if field in row:
                        event[field] = row[field]
                emit_event(args, event)
            return
