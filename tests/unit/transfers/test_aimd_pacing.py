"""Adaptive pacing (AIMD) gates every transfer worker.

The AIMD window wraps `transport.request`, download segments, whole-file downloads, upload-tree
files, pack parts, and repo chunks, so none of them can keep hammering the service after a 429.
"""

import hashlib
import threading
import time
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from gofile_tool.client import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers import aimd as aimd_mod
from gofile_tool.transfers import download_worker as dw_mod
from gofile_tool.transfers.aimd import AIMDController, gated, transfer_window
from gofile_tool.transfers.download import DownloadMixin
from gofile_tool.transfers.download_worker import _transfer_segmented, transfer_one

LINK = "https://store-eu1.gofile.io/download/direct/abc123"


class _Resp:
    def __init__(self, status_code: int, headers: dict[str, str], chunks: list[bytes]) -> None:
        self.status_code = status_code
        self.headers = headers
        self._chunks = chunks

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def iter_content(self, _size: int = 1 << 20) -> Any:
        return iter(self._chunks)


def _client(get_fn: Any, controller: Optional[AIMDController] = None) -> Any:
    class _Sess:
        def __enter__(self) -> "_Sess":
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def get(self, headers: dict[str, str]) -> Any:
            return get_fn(headers)

    client = SimpleNamespace(
        token="tok",
        retries=0,
        deadline=30.0,
        cancel_event=None,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        remaining=lambda end: 30.0,
        pause=lambda *a, **k: None,
        session=_Sess,
    )
    if controller is not None:
        client.transfer_window = lambda concurrency: controller
    return client


def test_transfer_window_duck_types_missing_or_foreign_controllers() -> None:
    assert transfer_window(SimpleNamespace(), 4) is None
    assert transfer_window(SimpleNamespace(), 4, fresh=True) is None
    assert transfer_window(SimpleNamespace(transfer_window=lambda n: "nope"), 4) is None
    controller = AIMDController(initial=1, min_window=1, max_window=1)
    assert transfer_window(SimpleNamespace(transfer_window=lambda n: controller), 4) is controller
    # A foreign client that does not record its windows is asked for one exactly as before.
    assert (
        transfer_window(SimpleNamespace(transfer_window=lambda n: controller), 4, fresh=True)
        is controller
    )
    started: list[int] = []
    recorder = SimpleNamespace(
        transfer_window=lambda n: controller, start_transfer=lambda: started.append(1)
    )
    assert transfer_window(recorder, 4) is controller
    assert transfer_window(recorder, 4, fresh=True) is controller
    assert started == [1]


def test_client_transfer_window_starts_fresh_for_every_transfer() -> None:
    client = Gofile(token="tok", auth_mode="api", adaptive_rate=True)
    window = client.transfer_window(8)
    assert window is not None
    assert window.snapshot() == {
        "window": 8,
        "min_window": 1,
        "max_window": 8,
        "in_flight": 0,
        "throttles": 0,
    }
    # A later, smaller budget (e.g. a single segment worker) reuses the same window.
    assert client.transfer_window(1) is window

    # A window that an earlier transfer shrank is dropped when the next transfer starts, and the
    # next transfer is sized by its own concurrency.
    window.release_throttle()
    assert window.snapshot()["window"] == 4
    client.start_transfer()
    assert client.transfer_window(3) is not window
    assert client.transfer_window(3).snapshot() == {
        "window": 3,
        "min_window": 1,
        "max_window": 3,
        "in_flight": 0,
        "throttles": 0,
    }

    # Off by default: no window, transfer workers run unthrottled.
    unthrottled = Gofile(token="tok", auth_mode="api")
    unthrottled.start_transfer()
    assert unthrottled.transfer_window(4) is None


def test_gated_without_controller_passes_through() -> None:
    assert gated(None, lambda a, b=2: a + b, 1) == 3
    with pytest.raises(ValueError):
        gated(None, _raise, ValueError("boom"))


def _raise(exc: BaseException) -> None:
    raise exc


def test_gated_shrinks_only_on_congestion_and_always_releases() -> None:
    controller = AIMDController(initial=4, min_window=1, max_window=4)

    with pytest.raises(GofileError) as rate:
        gated(controller, _raise, GofileError("RATE_LIMIT", "429"))
    assert rate.value.code == "RATE_LIMIT"
    assert controller.snapshot()["window"] == 2

    with pytest.raises(GofileError) as net:
        gated(controller, _raise, GofileError("NETWORK_ERROR", "timeout"))
    assert net.value.code == "NETWORK_ERROR"
    assert controller.snapshot()["window"] == 1

    # Deadline expiry, cancellation and integrity failures are not congestion:
    # they never shrink the window and never count as a throttle.
    calm = AIMDController(initial=4, min_window=1, max_window=4)
    for code in ("DEADLINE", "CANCELLED", "INTEGRITY_ERROR", "ACCESS_DENIED"):
        with pytest.raises(GofileError):
            gated(calm, _raise, GofileError(code, code))
    with pytest.raises(KeyboardInterrupt):
        gated(calm, _raise, KeyboardInterrupt())
    assert calm.snapshot() == {
        "window": 4,
        "min_window": 1,
        "max_window": 4,
        "in_flight": 0,
        "throttles": 0,
    }

    assert gated(controller, lambda: "done") == "done"
    assert controller.snapshot()["in_flight"] == 0
    assert controller.snapshot()["throttles"] == 2


def test_gated_reads_failure_dicts_from_transfer_helpers() -> None:
    controller = AIMDController(initial=4, min_window=1, max_window=4)

    throttled = gated(controller, lambda: {"ok": False, "error": {"code": "RATE_LIMIT"}})
    assert throttled["ok"] is False
    assert controller.snapshot()["window"] == 2
    assert controller.snapshot()["throttles"] == 1

    denied = gated(controller, lambda: {"ok": False, "error": {"code": "ACCESS_DENIED"}})
    assert denied["ok"] is False
    assert controller.snapshot()["window"] == 2

    # Malformed / successful payloads are successes for the window.
    gated(controller, lambda: {"ok": False, "error": "text"})
    gated(controller, lambda: {"ok": True})
    gated(controller, lambda: [1, 2, 3])
    assert controller.snapshot()["throttles"] == 1
    assert controller.snapshot()["in_flight"] == 0


def test_gated_never_exceeds_the_window() -> None:
    controller = AIMDController(initial=2, min_window=1, max_window=2)
    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def unit() -> int:
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(0.01)
            return 1
        finally:
            with lock:
                state["active"] -= 1

    threads = [threading.Thread(target=gated, args=(controller, unit)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert state["peak"] <= 2
    assert controller.snapshot()["in_flight"] == 0


def test_segmented_download_segments_share_the_window(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 1)
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    monkeypatch.setattr(
        dw_mod.transfer, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    size = 12
    lock = threading.Lock()
    state = {"active": 0, "peak": 0, "calls": 0}

    def get(headers: dict[str, str]) -> Any:
        start, end = (int(x) for x in headers["Range"][6:].split("-"))
        with lock:
            state["active"] += 1
            state["calls"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(0.02)
            payload = bytes((start + i) % 256 for i in range(end - start + 1))
            return _Resp(206, {"Content-Range": f"bytes {start}-{end}/{size}"}, [payload])
        finally:
            with lock:
                state["active"] -= 1

    controller = AIMDController(initial=1, min_window=1, max_window=1)
    with SafeStore(tmp_path, {"name": "seg.bin"}) as store:
        assert _transfer_segmented(
            _client(get, controller), store, LINK, size, 4, time.monotonic() + 30
        )
    assert state["calls"] == 4
    # Three segment workers were queued behind a one-slot window.
    assert state["peak"] == 1
    assert controller.snapshot() == {
        "window": 1,
        "min_window": 1,
        "max_window": 1,
        "in_flight": 0,
        "throttles": 0,
    }
    # Segments are written straight into the guarded `.part` file; commit happens in transfer_one.
    assert (tmp_path / "seg.bin.part").read_bytes() == bytes(range(12))


def test_segmented_download_throttles_the_window_on_429(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 1)
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    monkeypatch.setattr(
        dw_mod.transfer, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    size = 12

    def get(headers: dict[str, str]) -> Any:
        start, end = (int(x) for x in headers["Range"][6:].split("-"))
        if start == 0:
            payload = bytes((start + i) % 256 for i in range(end - start + 1))
            return _Resp(206, {"Content-Range": f"bytes {start}-{end}/{size}"}, [payload])
        return _Resp(429, {}, [])

    controller = AIMDController(initial=2, min_window=1, max_window=2)
    with SafeStore(tmp_path, {"name": "seg429.bin"}) as store:
        with pytest.raises(GofileError) as err:
            _transfer_segmented(
                _client(get, controller), store, LINK, size, 4, time.monotonic() + 30
            )
    assert err.value.code == "RATE_LIMIT"
    snapshot = controller.snapshot()
    assert snapshot["throttles"] >= 1
    assert snapshot["window"] == 1
    assert snapshot["in_flight"] == 0
    assert not (tmp_path / "seg429.bin").exists()
    assert not (tmp_path / "seg429.bin.part").exists()


def test_whole_file_download_is_gated_and_reports_throttles(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    monkeypatch.setattr(
        dw_mod.transfer, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    payload = b"abcd"
    entry = {
        "id": "fid",
        "name": "whole.bin",
        "size": len(payload),
        "md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
        "link": LINK,
    }

    ok_controller = AIMDController(initial=1, min_window=1, max_window=1)
    ok = transfer_one(
        _client(lambda headers: _Resp(200, {}, [payload]), ok_controller), entry, tmp_path
    )
    assert ok["ok"] is True
    assert (tmp_path / "whole.bin").read_bytes() == payload
    assert ok_controller.snapshot()["in_flight"] == 0
    assert ok_controller.snapshot()["throttles"] == 0

    slow_controller = AIMDController(initial=1, min_window=1, max_window=1)
    failed = transfer_one(
        _client(lambda headers: _Resp(429, {}, []), slow_controller),
        dict(entry, name="slow.bin"),
        tmp_path,
    )
    assert failed["ok"] is False
    assert failed["error"]["code"] == "RATE_LIMIT"
    assert slow_controller.snapshot()["throttles"] == 1
    assert slow_controller.snapshot()["in_flight"] == 0
    assert not (tmp_path / "slow.bin").exists()


def test_download_folder_reserves_a_window_for_every_transfer_unit(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    requested: list[int] = []
    fresh_calls: list[bool] = []
    captured: list[dict[str, Any]] = []

    def recorder(client: Any, concurrency: int, *, fresh: bool = False) -> None:
        requested.append(concurrency)
        fresh_calls.append(fresh)
        return None

    monkeypatch.setattr(aimd_mod, "transfer_window", recorder)

    class _Planner:
        deadline = 30.0

        def walk(self, code: str, *, password: Optional[str], _end: float) -> list[dict[str, Any]]:
            return [{"id": "x", "name": "a.bin", "size": 1}]

        def _get_one(
            self, f: dict[str, Any], outdir: Any, verify: bool = True, **kw: Any
        ) -> dict[str, Any]:
            captured.append(kw)
            return {"file": f["name"], "ok": True}

    results = DownloadMixin.download(_Planner(), "code", tmp_path, workers=2, segments=3)
    assert results == [{"file": "a.bin", "ok": True}]
    assert requested == [6] and fresh_calls == [True]
    assert captured[-1]["segments"] == 3
    assert "discard_on_cancel" not in captured[-1]

    # Cancelled MCP downloads must not leave partial payloads behind.
    DownloadMixin.download(_Planner(), "code", tmp_path, discard_on_cancel=True)
    assert captured[-1]["discard_on_cancel"] is True
    assert requested == [6, 4] and fresh_calls == [True, True]
