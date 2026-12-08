"""Observability: JSON event log, metrics, timers, health snapshot."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from gofile_tool.observability import JsonEventLogger, Metrics, Timer, health_snapshot


def test_observability() -> None:
    metrics = Metrics()
    metrics.inc("requests")
    metrics.inc("requests", 2)
    metrics.gauge("workers", 4)
    metrics.observe("latency", 1.5)
    metrics.observe("latency", 2.5)
    with pytest.raises(ValueError):
        metrics.inc("requests", -1)
    snap = metrics.snapshot()
    assert snap["counters"]["requests"] == 3
    assert snap["gauges"]["workers"] == 4
    assert snap["observations"]["latency"]["max"] == 2.5
    text = metrics.to_prometheus()
    assert "requests 3" in text and "latency_count 2" in text
    empty = Metrics()
    assert empty.to_prometheus() == ""
    with Timer(metrics, "timer"):
        pass
    assert "timer" in metrics.snapshot()["observations"]
    stream = io.StringIO()
    logger = JsonEventLogger(stream)
    logger.emit("hello", value=1)
    assert logger.close() is None
    assert json.loads(stream.getvalue())["event"] == "hello"
    health = health_snapshot(metrics, extra={"version": "x"})
    assert health["ok"] and health["extra"]["version"] == "x"
    assert health_snapshot(metrics)["extra"] == {}


def test_metrics_write_json(tmp_path: Path) -> None:
    metrics = Metrics()
    metrics.inc("x")
    target = tmp_path / "metrics.json"
    metrics.write_json(target)
    assert json.loads(target.read_text())["counters"]["x"] == 1
