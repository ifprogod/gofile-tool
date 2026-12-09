"""Cleanup errors must not mask the operation error already being handled."""

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.filesystem import store as module
from gofile_tool.jobs.journal import Journal


@pytest.mark.parametrize("released", [False, True])
def test_enter_keeps_primary_lock_error_when_cleanup_fails(tmp_path, monkeypatch, released):
    store = module.SafeStore(tmp_path, {"name": "file"})
    real_close = store.close
    primary = GofileError("BUSY", "injected primary lock failure")

    def fail_lock(fd):
        raise primary

    def fail_close():
        if released:
            real_close()
        raise OSError("injected cleanup failure")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(module.locks, "lock_file", fail_lock)
            patch.setattr(module.store, "lock_file", fail_lock)
            patch.setattr(store, "close", fail_close)
            with pytest.raises(GofileError) as error:
                store.__enter__()
            assert error.value is primary
    finally:
        if not released:
            real_close()


@pytest.mark.parametrize("kind", ["store", "journal"])
@pytest.mark.parametrize("released", [False, True])
def test_exit_keeps_primary_body_error_when_cleanup_fails(tmp_path, monkeypatch, kind, released):
    context = module.SafeStore(tmp_path, {"name": "file"}) if kind == "store" else Journal(tmp_path)
    store = context if kind == "store" else context.store
    real_close = store.close
    primary = GofileError("INTEGRITY_ERROR", "injected primary body failure")

    def fail_close():
        if released:
            real_close()
        raise OSError("injected cleanup failure")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(store, "close", fail_close)
            with pytest.raises(GofileError) as error:
                with context:
                    raise primary
            assert error.value is primary
    finally:
        if not released:
            real_close()


@pytest.mark.parametrize("kind", ["store", "journal"])
def test_exit_reports_close_failure_after_successful_body(tmp_path, monkeypatch, kind):
    context = module.SafeStore(tmp_path, {"name": "file"}) if kind == "store" else Journal(tmp_path)
    store = context if kind == "store" else context.store
    real_close = store.close

    def fail_close():
        real_close()
        raise OSError("injected cleanup failure")

    with monkeypatch.context() as patch:
        patch.setattr(store, "close", fail_close)
        with pytest.raises(OSError, match="injected cleanup failure"):
            with context:
                pass


def test_exit_without_context_arguments_reports_close_failure(tmp_path, monkeypatch):
    store = module.SafeStore(tmp_path, {"name": "file"})

    def fail_close():
        raise OSError("injected cleanup failure")

    monkeypatch.setattr(store, "close", fail_close)
    with pytest.raises(OSError, match="injected cleanup failure"):
        store.__exit__()
