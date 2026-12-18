"""Best-effort transfer activity telemetry for the TUI throughput panel.

Downloads append rolling throughput samples and completion events to a small
journal under ``$XDG_STATE_HOME/gofile-tool`` and keep a coarse active-transfer
marker for the ETA readout. Every operation is best-effort: telemetry never fails
a transfer, and a corrupt, missing, or stale journal degrades to an empty panel.

Journal lines are JSON objects with a wall-clock ``t`` and an ``op``:

- ``sample`` — bytes streamed since the previous sample (throttled ~1/s)
- ``download`` / ``upload`` — one completed file (``bytes``, ``duration_ms``)
- ``segment_retry`` — a segment requeued by ``--adaptive-schedule`` (``segment``)
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

JOURNAL_NAME = "gft.activity.jsonl"
MARKER_NAME = "gft.active.json"
JOURNAL_MAX_LINES = 512
WINDOW_S = 10.0
EWMA_ALPHA = 0.3
SAMPLE_INTERVAL_S = 1.0
MARKER_TTL_S = 30.0
SPARK_BLOCKS = "▁▂▃▄▅▆▇█"

_lock = threading.Lock()
_active: dict[str, Any] = {"op": None, "total": 0, "live": 0, "delta": 0, "t_sample": 0.0}


def state_dir() -> Path:
    """Return the telemetry state root honoring ``$XDG_STATE_HOME``."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "gofile-tool"


def _journal_path() -> Path:
    return state_dir() / JOURNAL_NAME


def _marker_path() -> Path:
    return state_dir() / MARKER_NAME


def _append_line(payload: dict[str, Any]) -> None:
    """Append one JSON line and trim the journal past twice its budget (best-effort)."""
    try:
        path = _journal_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(payload, separators=(",", ":")) + "\n"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
        if path.stat().st_size > JOURNAL_MAX_LINES * 160:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > JOURNAL_MAX_LINES:
                path.write_text("\n".join(lines[-JOURNAL_MAX_LINES:]) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass


def _write_marker() -> None:
    """Persist the active-transfer marker from the locked session state (best-effort)."""
    try:
        path = _marker_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "t": time.time(),
            "op": _active["op"],
            "total": int(_active["total"]),
            "done": int(_active["live"]),
        }
        path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    except (OSError, ValueError):
        pass


def begin_session(op: str, total: int) -> None:
    """Start (or extend) the active transfer session used for live progress."""
    with _lock:
        if _active["op"] is None:
            _active.update(
                op=op, total=max(0, int(total)), live=0, delta=0, t_sample=time.monotonic()
            )
        else:
            _active["total"] = int(_active["total"]) + max(0, int(total))


def end_session() -> None:
    """Drop the session and remove the marker (best-effort; stale markers also expire)."""
    with _lock:
        _active.update(op=None, total=0, live=0, delta=0, t_sample=0.0)
        try:
            _marker_path().unlink(missing_ok=True)
        except OSError:
            pass


def note_chunk(nbytes: int) -> None:
    """Record streamed bytes; throttled to one sample + marker write per second."""
    if nbytes <= 0:
        return
    with _lock:
        if _active["op"] is None:
            return
        _active["live"] = int(_active["live"]) + int(nbytes)
        _active["delta"] = int(_active["delta"]) + int(nbytes)
        now = time.monotonic()
        if now - float(_active["t_sample"]) < SAMPLE_INTERVAL_S:
            return
        _active["t_sample"] = now
        pending = int(_active["delta"])
        _active["delta"] = 0
        _append_line({"t": time.time(), "op": "sample", "bytes": pending})
        _write_marker()


def append_event(op: str, *, bytes: int = 0, duration_ms: int = 0, **extra: Any) -> None:
    """Append one completion/retry event (best-effort; never raises)."""
    payload: dict[str, Any] = {"t": time.time(), "op": op, "bytes": int(bytes)}
    if duration_ms:
        payload["ms"] = int(duration_ms)
    for key, value in extra.items():
        payload[key] = value
    with _lock:
        _append_line(payload)


def _read_events(now: float) -> list[dict[str, Any]]:
    """Parse the journal, dropping malformed lines and far-future stamps (best-effort)."""
    try:
        text = _journal_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    events: list[dict[str, Any]] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(item, dict) or not isinstance(item.get("t"), (int, float)):
            continue
        if float(item["t"]) > now + 1.0:
            continue
        events.append(item)
    return events


def read_activity(window_s: float = WINDOW_S, now: Optional[float] = None) -> dict[str, Any]:
    """Return the rolling throughput window for the TUI panel.

    ``points`` holds one bytes-per-second bucket per second of the window
    (oldest first). Live ``sample`` events drive the series when present;
    completion events are the fallback for activity without samples (uploads).
    """
    if window_s <= 0:
        return {"points": [], "ewma_bps": 0.0, "retries": 0, "events": 0}
    stamp = time.time() if now is None else now
    start = stamp - window_s
    events = [e for e in _read_events(stamp) if float(e["t"]) >= start]
    buckets = [0.0] * max(1, int(window_s))
    span = float(window_s)

    def feed(items: list[dict[str, Any]]) -> None:
        for item in items:
            # Events are pre-filtered to t >= start, so the index only needs the
            # upper clamp for an event stamped exactly at `now`.
            idx = min(int((float(item["t"]) - start) / span * len(buckets)), len(buckets) - 1)
            raw = item.get("bytes")
            if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
                buckets[idx] += float(raw)

    samples = [e for e in events if e.get("op") == "sample"]
    if samples:
        feed(samples)
    else:
        feed([e for e in events if e.get("op") in ("download", "upload")])
    retries = sum(1 for e in events if e.get("op") == "segment_retry")
    ewma = 0.0
    seen = False
    for rate in buckets:
        ewma = rate if not seen else EWMA_ALPHA * rate + (1 - EWMA_ALPHA) * ewma
        seen = True
    return {
        "points": [int(rate) for rate in buckets],
        "ewma_bps": ewma,
        "retries": retries,
        "events": len(events),
    }


def read_active(now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Return the active-transfer marker, or None when missing, corrupt, or stale."""
    stamp = time.time() if now is None else now
    try:
        raw = _marker_path().read_text(encoding="utf-8")
        item = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(item, dict):
        return None
    t = item.get("t")
    total = item.get("total")
    done = item.get("done")
    if not isinstance(t, (int, float)) or isinstance(t, bool):
        return None
    if stamp - float(t) > MARKER_TTL_S:
        return None
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        return None
    if not isinstance(done, int) or isinstance(done, bool) or done < 0:
        return None
    return {
        "op": str(item.get("op") or ""),
        "total": total,
        "done": min(done, total),
        "t": float(t),
    }


def sparkline(values: list[float]) -> str:
    """Render values as a one-line block sparkline; an empty series renders empty."""
    if not values:
        return ""
    finite = [float(v) for v in values]
    lo, hi = min(finite), max(finite)
    if hi <= lo:
        return SPARK_BLOCKS[0] * len(finite)
    scale = (len(SPARK_BLOCKS) - 1) / (hi - lo)
    return "".join(SPARK_BLOCKS[int(round((v - lo) * scale))] for v in finite)
