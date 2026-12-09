"""Fault-injection tests for token-export descriptor cleanup."""

import os
from types import SimpleNamespace
from unittest.mock import Mock

from gofile_tool.cli import engine


def _fail_after_closing(monkeypatch):
    real_close = os.close
    calls = []

    def fail_close(fd):
        calls.append(fd)
        real_close(fd)
        raise OSError("synthetic close failure")

    monkeypatch.setattr(engine.os, "close", fail_close)
    return calls


def test_close_failure_keeps_original_error_and_attempts_cleanup(tmp_path, monkeypatch):
    path = tmp_path / "token"
    monkeypatch.setattr(engine.runner, "Gofile", Mock(side_effect=ValueError("synthetic failure")))
    calls = _fail_after_closing(monkeypatch)
    envelope, code, _ = engine.run(["doctor", "--export-token", str(path)])
    assert code == 2 and envelope["error"]["code"] == "INVALID_INPUT"
    assert any("close" in w.lower() for w in envelope["warnings"])
    assert not path.exists()
    assert len(calls) == 1


def test_close_failure_after_success_reports_possible_completion(tmp_path, monkeypatch):
    path = tmp_path / "token"
    monkeypatch.setattr(
        engine.runner, "Gofile", Mock(return_value=SimpleNamespace(token="synthetic", warnings=[]))
    )
    monkeypatch.setattr(engine.runner, "execute", Mock(return_value={"result": "synthetic"}))
    calls = _fail_after_closing(monkeypatch)
    envelope, code, _ = engine.run(["doctor", "--export-token", str(path)])
    assert code == 6 and not envelope["ok"]
    assert envelope["error"]["code"] == "FILESYSTEM_ERROR"
    assert "may already have completed" in envelope["error"]["message"]
    assert envelope["data"] == {"result": "synthetic"}
    assert path.read_text() == "synthetic\n"
    assert len(calls) == 1


def test_force_close_failure_never_retries_close_and_preserves_old_file(tmp_path, monkeypatch):
    path = tmp_path / "token"
    path.write_text("old")
    monkeypatch.setattr(
        engine.runner, "Gofile", Mock(return_value=SimpleNamespace(token="synthetic", warnings=[]))
    )
    calls = _fail_after_closing(monkeypatch)
    envelope, code, _ = engine.run(["doctor", "--export-token", str(path), "--force"])
    assert code == 6 and envelope["error"]["code"] == "FILESYSTEM_ERROR"
    assert path.read_text() == "old"
    assert len(calls) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["token"]


def test_force_close_fails_before_release_without_retry(tmp_path, monkeypatch):
    path = tmp_path / "token"
    path.write_text("old")
    monkeypatch.setattr(
        engine.runner, "Gofile", Mock(return_value=SimpleNamespace(token="synthetic", warnings=[]))
    )
    real_close = os.close
    calls = []

    def fail_before_close(fd):
        calls.append(fd)
        raise OSError("synthetic close failure")

    monkeypatch.setattr(engine.os, "close", fail_before_close)
    try:
        envelope, code, _ = engine.run(["doctor", "--export-token", str(path), "--force"])
        assert code == 6 and envelope["error"]["code"] == "FILESYSTEM_ERROR"
        assert path.read_text() == "old"
        assert len(calls) == 1
    finally:
        for fd in calls:
            real_close(fd)
