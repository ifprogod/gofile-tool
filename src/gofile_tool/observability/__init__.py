"""Dependency-free metrics, JSON events, and Prometheus export."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional, TextIO


class Metrics:
    """Thread-safe counters, gauges, and observations."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, float] = {}
        self._gauges: dict[str, float] = {}
        self._observations: dict[str, list[float]] = {}

    def inc(self, name: str, value: float = 1.0) -> None:
        """Add `value` to counter `name`; counters never decrease."""
        if value < 0:
            raise ValueError("Counters cannot decrease")
        with self._lock:
            self._counters[name] = self._counters.get(name, 0.0) + value

    def gauge(self, name: str, value: float) -> None:
        """Set gauge `name` to `value`."""
        with self._lock:
            self._gauges[name] = value

    def observe(self, name: str, value: float) -> None:
        """Append one observation to `name`."""
        with self._lock:
            self._observations.setdefault(name, []).append(float(value))

    def snapshot(self) -> dict[str, Any]:
        """Return a consistent copy of the counters, gauges, and observation statistics."""
        with self._lock:
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "observations": {
                    name: {
                        "count": len(values),
                        "sum": sum(values),
                        "max": max(values) if values else 0.0,
                    }
                    for name, values in self._observations.items()
                },
            }

    def to_prometheus(self) -> str:
        """Render the current snapshot in the Prometheus text exposition format."""
        snap = self.snapshot()
        lines: list[str] = []
        for name, value in sorted(snap["counters"].items()):
            lines.append(f"# TYPE {name} counter")
            lines.append(f"{name} {value}")
        for name, value in sorted(snap["gauges"].items()):
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name} {value}")
        for name, stats in sorted(snap["observations"].items()):
            lines.append(f"# TYPE {name} summary")
            lines.append(f"{name}_count {stats['count']}")
            lines.append(f"{name}_sum {stats['sum']}")
            lines.append(f"{name}_max {stats['max']}")
        return "\n".join(lines) + ("\n" if lines else "")

    def write_json(self, path: str | Path) -> None:
        """Write the current snapshot as JSON to `path` through a temporary file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.snapshot(), indent=2, sort_keys=True), encoding="utf-8"
        )
        temporary.replace(target)


class Timer:
    """Context manager that records the elapsed time of its block as an observation."""

    def __init__(self, metrics: Metrics, name: str) -> None:
        self.metrics = metrics
        self.name = name
        self.started = 0.0

    def __enter__(self) -> "Timer":
        self.started = time.monotonic()
        return self

    def __exit__(self, *args: object) -> None:
        self.metrics.observe(self.name, time.monotonic() - self.started)


class JsonEventLogger:
    """Write one JSON object per line; never interpolate untrusted format strings."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self._lock = threading.Lock()

    def emit(self, event: str, **fields: Any) -> None:
        """Write one JSON event line and flush it."""
        record = {"event": event, **fields}
        line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        with self._lock:
            self.stream.write(line + "\n")
            self.stream.flush()

    def close(self) -> None:
        """Keep the caller-owned stream open; closing is the caller's responsibility."""
        return None


def health_snapshot(metrics: Metrics, *, extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Return a health payload with the metric snapshot and optional extra fields."""
    return {"ok": True, "metrics": metrics.snapshot(), "extra": extra or {}}
