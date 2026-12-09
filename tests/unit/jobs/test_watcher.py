"""Directory watcher run and stop contracts."""

from __future__ import annotations

import threading
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.jobs import watcher
from tests.support.gateway import GatewayClient


def test_watch_directory_runs_and_stops(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    events: list[dict[str, Any]] = []
    stop = threading.Event()
    res = watcher.watch_directory(
        client,
        src,
        "root1",
        interval=0.01,
        max_cycles=2,
        on_sync=events.append,
        stop_event=stop,
    )
    assert res["ok"] is True and res["cycles"] == 2
    assert res["sync_runs"] == 1
    assert events and events[0]["uploaded"] == 1

    with pytest.raises(GofileError, match="poll interval"):
        watcher.watch_directory(client, src, "root1", interval=0)
    with pytest.raises(GofileError, match="max_cycles"):
        watcher.watch_directory(client, src, "root1", max_cycles=-1)
    with pytest.raises(GofileError, match="existing directory"):
        watcher.watch_directory(client, tmp_path / "missing", "root1")


def test_watch_directory_stop_event_breaks_loop(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched2"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    stop = threading.Event()
    stop.set()
    res = watcher.watch_directory(client, src, "root1", interval=0.01, stop_event=stop)
    assert res["cycles"] == 0 and res["sync_runs"] == 0


def test_watch_directory_without_stop_event_and_without_callback(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched3"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    res = watcher.watch_directory(client, src, "root1", interval=0.01, max_cycles=2)
    assert res["cycles"] == 2 and res["sync_runs"] == 1


def test_watch_directory_stop_event_during_wait(tmp_path: Path) -> None:
    client = GatewayClient()
    src = tmp_path / "watched4"
    src.mkdir()
    (src / "a.txt").write_bytes(b"watch me")

    stop = threading.Event()
    timer = threading.Timer(0.05, stop.set)
    timer.start()
    res = watcher.watch_directory(
        client, src, "root1", interval=0.01, max_cycles=0, stop_event=stop
    )
    timer.cancel()
    assert res["cycles"] >= 1


class _WatchClient:
    def require_owner(self) -> None:
        return None


def _watched(tmp_path: Path) -> Path:
    source = tmp_path / "watched"
    source.mkdir()
    (source / "a.txt").write_bytes(b"watch me")
    return source


def test_watch_directory_survives_failed_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _watched(tmp_path)
    stop = threading.Event()
    calls: list[int] = []
    errors: list[Exception] = []

    def flaky(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise GofileError("NETWORK_ERROR", "boom")
        stop.set()
        return {"uploaded": 2}

    monkeypatch.setattr(watcher, "sync_push", flaky)
    result = watcher.watch_directory(
        _WatchClient(),
        source,
        "root1",
        interval=0.01,
        max_cycles=0,
        on_error=errors.append,
        stop_event=stop,
    )
    # The failed cycle is retried, not fatal, and the result reports it.
    assert result["ok"] is True and result["cycles"] == 2
    assert result["sync_runs"] == 1 and result["total_uploaded"] == 2
    assert result["errors"] == 1 and "boom" in result["last_error"]
    assert [type(error).__name__ for error in errors] == ["GofileError"]

    # A vanished file (OSError) without an error hook still keeps the loop alive.
    stop2 = threading.Event()

    def vanishing(*args: Any, **kwargs: Any) -> dict[str, Any]:
        stop2.set()
        raise FileNotFoundError(2, "vanished")

    monkeypatch.setattr(watcher, "sync_push", vanishing)
    result2 = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=0, stop_event=stop2
    )
    assert result2["errors"] == 1 and result2["sync_runs"] == 0
    assert "FileNotFoundError" in result2["last_error"]

    # A file that disappears while the tree is being inspected is the same class of error.
    stop3 = threading.Event()

    def ghost(root: Path, **kwargs: Any) -> dict[str, Any]:
        stop3.set()
        return {"files": [{"path": "ghost.txt"}]}

    monkeypatch.setattr(watcher, "plan_upload", ghost)
    result3 = watcher.watch_directory(
        _WatchClient(), source, "root1", interval=0.01, max_cycles=0, stop_event=stop3
    )
    assert result3["errors"] == 1 and "FileNotFoundError" in result3["last_error"]


def test_watch_directory_bounded_runs_still_fail_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _watched(tmp_path)

    def denied(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise GofileError("ACCESS_DENIED", "not the owner")

    monkeypatch.setattr(watcher, "sync_push", denied)
    with pytest.raises(GofileError) as caught:
        watcher.watch_directory(_WatchClient(), source, "root1", max_cycles=3)
    assert caught.value.code == "ACCESS_DENIED"

    def vanished(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise FileNotFoundError(2, "vanished")

    monkeypatch.setattr(watcher, "sync_push", vanished)
    with pytest.raises(FileNotFoundError):
        watcher.watch_directory(_WatchClient(), source, "root1", max_cycles=1)


def test_watch_command_reports_continuous_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from gofile_tool.cli import command_handlers

    captured: dict[str, Any] = {}

    def fake_watch(client: Any, target: str, folder_id: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        captured["target"] = target
        captured["folder_id"] = folder_id
        kwargs["on_error"](GofileError("NETWORK_ERROR", "upstream down"))
        return {"errors": 1}

    monkeypatch.setattr(watcher, "watch_directory", fake_watch)
    args = Namespace(
        folder_id="root1",
        target="watched",
        workers=512,
        watch_interval=0.25,
        max_cycles=0,
        hash_cache="hc.db",
    )
    result = command_handlers.run_watch_command(_WatchClient(), args, {"include": ["*.txt"]})
    assert result == {"errors": 1}
    assert captured["interval"] == 0.25 and captured["max_cycles"] == 0
    assert captured["workers"] == 256 and captured["hash_cache"] == "hc.db"
    assert captured["include"] == ["*.txt"]
    assert "gft watch: upstream down" in capsys.readouterr().err
