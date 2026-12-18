"""JSON Lines progress events for ``--stream-json`` (additive machine output).

Events are emitted on stdout while the command runs; the final envelope (the same
document ``--json`` prints) stays the last line, so a consumer can stream ``file_done``
records and still parse the summary with the existing envelope parser.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any

_LOCK = threading.Lock()


def emit_event(args: Any, event: Mapping[str, Any]) -> None:
    """Print one progress event when `args` enables ``--stream-json``; else no-op."""
    if args is None or not getattr(args, "stream_json", False):
        return
    payload: dict[str, Any] = {"schema_version": "1"}
    payload.update(event)
    line = json.dumps(payload, ensure_ascii=True, default=str)
    with _LOCK:
        print(line, flush=True)
