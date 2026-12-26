"""Foreground queue worker uses a lease and stops without replaying failures."""

from __future__ import annotations

import json
import signal
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.jobs.download_queue import cli
from gofile_tool.jobs.download_queue.queue import DownloadQueue
from gofile_tool.jobs.download_queue.worker import run_worker


def test_worker_processes_new_jobs_without_retrying_failed_ones(tmp_path: Path) -> None:
    queue = DownloadQueue(tmp_path / "queue")
    queue.add("code1", str(tmp_path / "out"))
    stop = threading.Event()
    calls: list[str] = []

    def download(code: str, out: str, **kwargs: Any) -> list[dict[str, Any]]:
        calls.append(code)
        stop.set()
        return [{"ok": False}]

    client = SimpleNamespace(token="test-token", cancel_event=None, download=download)
    summary = run_worker(queue, client, stop, poll_interval=0.01)
    assert summary == {"total": 1, "completed": 0, "failed": 1, "status": "stopped"}
    assert calls == ["code1"]
    assert queue.list()[0]["status"] == "failed"
    assert "test-token" not in json.dumps(queue.list())


def test_worker_waits_and_finds_a_later_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = DownloadQueue(tmp_path / "queue")
    stop = threading.Event()
    calls: list[str] = []

    def wait(timeout: float) -> bool:
        queue.add("later", str(tmp_path / "out"))
        return False

    def download(code: str, out: str, **kwargs: Any) -> list[dict[str, Any]]:
        calls.append(code)
        stop.set()
        return [{"ok": True}]

    monkeypatch.setattr(stop, "wait", wait)
    client = SimpleNamespace(token="test-token", cancel_event=None, download=download)
    assert run_worker(queue, client, stop, poll_interval=0.1)["completed"] == 1
    assert calls == ["later"]


def test_worker_rejects_bad_configuration_and_duplicate_worker(tmp_path: Path) -> None:
    queue = DownloadQueue(tmp_path / "queue")
    stop = threading.Event()
    client = SimpleNamespace(token="test-token", cancel_event=None)
    for interval in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(GofileError, match="poll interval"):
            run_worker(queue, client, stop, poll_interval=interval)
    with pytest.raises(GofileError, match="explicit account token"):
        run_worker(queue, SimpleNamespace(token=None), stop)
    with SafeStore(queue.root, {"name": "queue-worker"}):
        with pytest.raises(GofileError) as err:
            run_worker(queue, client, stop)
    assert err.value.code == "BUSY"


def test_worker_stops_between_jobs(tmp_path: Path) -> None:
    queue = DownloadQueue(tmp_path / "queue")
    queue.add("code1", str(tmp_path / "out"))
    queue.add("code2", str(tmp_path / "out"))
    stop = threading.Event()

    def download(code: str, out: str, **kwargs: Any) -> list[dict[str, Any]]:
        stop.set()
        return [{"ok": True}]

    client = SimpleNamespace(token="test-token", cancel_event=None, download=download)
    assert run_worker(queue, client, stop)["total"] == 1
    assert sorted(job["status"] for job in queue.list()) == ["done", "queued"]


def test_worker_signal_handlers_are_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gofile_tool.jobs.download_queue import worker

    previous = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))

    def fake_run(queue: Any, client: Any, stop: threading.Event, **kwargs: Any) -> dict[str, Any]:
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler)
        handler(signal.SIGTERM, None)
        assert stop.is_set()
        return {"status": "stopped"}

    monkeypatch.setattr(worker, "run_worker", fake_run)
    assert cli._run_worker(DownloadQueue(tmp_path), object(), 1.0) == {"status": "stopped"}
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == previous


def test_worker_cli_options_and_client_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    root = str(tmp_path / "q")
    for args in (
        ["worker", "--resume"],
        ["worker", "--jobs", "2"],
        ["worker", "target"],
        ["list", "--poll-interval", "1"],
    ):
        assert cli.main(["--queue-dir", root, *args]) == 2
        assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_INPUT"

    closed: list[bool] = []
    monkeypatch.setattr(
        "gofile_tool.Gofile", lambda **kwargs: SimpleNamespace(close=lambda: closed.append(True))
    )
    monkeypatch.setattr(
        cli, "_run_worker", lambda q, c, poll: {"status": "stopped", "interval": poll}
    )
    assert cli.main(["worker", "--queue-dir", root, "--poll-interval", "3"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["result"]["interval"] == 3
    assert closed == [True]


def test_worker_does_not_retry_previously_failed_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = DownloadQueue(tmp_path / "queue")
    job = queue.add("code", str(tmp_path / "out"))
    client = SimpleNamespace(
        token="test-token", cancel_event=None, download=lambda *a, **k: [{"ok": False}]
    )
    assert queue.run(job["id"], client)["status"] == "failed"
    stop = threading.Event()

    def stop_wait(timeout: float) -> bool:
        stop.set()
        return True

    monkeypatch.setattr(stop, "wait", stop_wait)
    assert run_worker(queue, client, stop)["total"] == 0
    assert queue.status(job["id"])["attempts"] == 1
