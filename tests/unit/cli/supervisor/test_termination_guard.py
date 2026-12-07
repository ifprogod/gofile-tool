"""Signal policy is scoped and never registered from a library worker thread."""

import signal
import threading

import pytest

from gofile_tool.cli import supervisor


def test_termination_guard_restores_handler(monkeypatch):
    monkeypatch.setattr(supervisor.os, "name", "posix")
    previous = signal.getsignal(signal.SIGTERM)
    with pytest.raises(KeyboardInterrupt):
        with supervisor.termination_guard():
            handler = signal.getsignal(signal.SIGTERM)
            assert callable(handler)
            handler(signal.SIGTERM, None)
    assert signal.getsignal(signal.SIGTERM) == previous


def test_termination_guard_non_main_thread():
    results = []

    def work():
        with supervisor.termination_guard():
            results.append("no signal registration")

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert results == ["no signal registration"]


def test_termination_guard_non_posix(monkeypatch):
    monkeypatch.setattr(supervisor.os, "name", "nt")
    with supervisor.termination_guard():
        assert signal.getsignal(signal.SIGTERM) is not None
