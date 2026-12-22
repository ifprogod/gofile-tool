"""JSON Lines progress events for ``--stream-json`` (additive machine output).

Events are emitted on stdout while the command runs; the final envelope (the same
document ``--json`` prints) stays the last line, so a consumer can stream ``file_done``
records and still parse the summary with the existing envelope parser.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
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
