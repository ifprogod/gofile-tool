"""Upload regions: fastest-region probe and the cached upload URL."""

import threading
from typing import Any
from unittest.mock import MagicMock

import pytest

from gofile_tool.transfers import upload_regions


def test_probe_fastest_region_and_cached_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake per-thread clock makes the fastest-region choice deterministic.

    The probe measures wall time around each OPTIONS call, so a timing-based
    fake (real ``time.sleep``) is flaky on loaded CI runners: thread-start
    skew once flipped the winner on macos (2026-12-16). Here each fake
    thread owns its own logical clock, which the fake session advances by
    exactly that region's configured delay — the measured latency equals the
    configured delay no matter how the OS schedules the worker threads, and
    the test needs no real sleeping.
    """
    delays = {"eu-par": 0.05, "na-phx": 0.01}

    class FakeClock:
        """Per-thread logical monotonic clock (only ``monotonic`` is used)."""

        def __init__(self) -> None:
            self._local = threading.local()

        def advance(self, delta: float) -> None:
            self._local.value = getattr(self._local, "value", 0.0) + delta

        def monotonic(self) -> float:
            return getattr(self._local, "value", 0.0)

    clock = FakeClock()
    # The module does ``import time`` and only ever calls ``time.monotonic``;
    # swap the module-global name so only this SUT sees the fake clock.
    monkeypatch.setattr(upload_regions, "time", clock)

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def options(self, url: str, timeout: float = 1.0, allow_redirects: bool = False) -> Any:
            for region, delay in delays.items():
                if region in url:
                    clock.advance(delay)
                    break
            else:
                clock.advance(0.08)
            resp = MagicMock()
            resp.status_code = 200
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = None
            return resp

    region, url = upload_regions.probe_fastest_region(FakeSession, timeout=2.0)
    assert region == "na-phx"
    assert "upload-na-phx.gofile.io" in url
