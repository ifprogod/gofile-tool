"""Process hardening limits: core-dump lockdown, mlock probe, and buffer wiping."""

from __future__ import annotations

import resource

from gofile_tool import process_hardening as hardening


def test_disable_core_dumps_sets_hard_limit_to_zero(monkeypatch):
    monkeypatch.delenv(hardening.ALLOW_CORE_ENV, raising=False)
    assert hardening.disable_core_dumps() == "disabled"
    soft, _hard = resource.getrlimit(resource.RLIMIT_CORE)
    assert soft == 0


def test_disable_core_dumps_honors_debug_escape_hatch(monkeypatch):
    monkeypatch.setenv(hardening.ALLOW_CORE_ENV, "1")
    assert hardening.disable_core_dumps() == "allowed(env)"


def test_disable_core_dumps_reports_unsupported_when_setrlimit_refuses(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise OSError("no such limit")

    monkeypatch.delenv(hardening.ALLOW_CORE_ENV, raising=False)
    monkeypatch.setattr(hardening.resource, "setrlimit", _boom)
    assert hardening.disable_core_dumps() == "unsupported"


def test_harden_process_returns_core_dump_mode(monkeypatch):
    monkeypatch.setenv(hardening.ALLOW_CORE_ENV, "true")
    assert hardening.harden_process() == {"core_dumps": "allowed(env)"}


def test_zeroize_wipes_buffer_and_skips_empty():
    buffer = bytearray(b"secret-material")
    hardening.zeroize(buffer)
    assert bytes(buffer) == b"\x00" * len(b"secret-material")
    hardening.zeroize(bytearray())  # no-op, must not raise


def test_lock_memory_takes_and_releases_lock():
    buffer = bytearray(b"lock-this-key")
    locked = hardening.lock_memory(buffer)
    assert locked in (True, False)
    if locked:
        hardening.unlock_memory(buffer)


def test_lock_memory_rejects_empty_buffer():
    assert hardening.lock_memory(bytearray()) is False
    hardening.unlock_memory(bytearray())  # no-op, must not raise


def test_lock_memory_returns_false_when_cdll_unavailable(monkeypatch):
    def _boom(_name):
        raise OSError("no dynamic loader")

    monkeypatch.setattr(hardening.ctypes, "CDLL", _boom)
    assert hardening.lock_memory(bytearray(b"x")) is False


def test_lock_memory_returns_false_when_mlock_missing(monkeypatch):
    class _NoMlock:
        pass

    monkeypatch.setattr(hardening.ctypes, "CDLL", lambda _name: _NoMlock())
    assert hardening.lock_memory(bytearray(b"x")) is False


def test_unlock_memory_swallows_loader_failures(monkeypatch):
    def _boom(_name):
        raise OSError("no dynamic loader")

    monkeypatch.setattr(hardening.ctypes, "CDLL", _boom)
    hardening.unlock_memory(bytearray(b"x"))  # must not raise


def test_unlock_memory_declares_munlock_signature(monkeypatch):
    """`munlock` must be called with typed arguments, never an untyped variadic."""
    calls: list[tuple[object, object, object, int]] = []

    class _FakeMunlock:
        argtypes: object = None
        restype: object = None

        def __call__(self, addr: object, size: int) -> int:
            calls.append((self.argtypes, self.restype, addr, size))
            return 0

    class _FakeLibc:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.munlock = _FakeMunlock()

    monkeypatch.setattr(hardening.ctypes, "CDLL", _FakeLibc)
    hardening.unlock_memory(bytearray(b"x" * 8))
    assert len(calls) == 1
    argtypes, restype, _addr, size = calls[0]
    assert argtypes == [hardening.ctypes.c_void_p, hardening.ctypes.c_size_t]
    assert restype == hardening.ctypes.c_int
    assert size == 8


def test_hardening_report_shape_and_probe():
    report = hardening.hardening_report()
    assert report["core_dumps"] in {"disabled", "enabled", "unknown"}
    assert report["core_dumps_allowed_by_env"] is False
    assert report["mlock"] in {"ok", "unavailable"}
    assert report["zeroize"] == "ok"


def test_hardening_report_reflects_env_flag(monkeypatch):
    monkeypatch.setenv(hardening.ALLOW_CORE_ENV, "yes")
    report = hardening.hardening_report()
    assert report["core_dumps_allowed_by_env"] is True


def test_hardening_report_when_memory_lock_is_unavailable(monkeypatch):
    monkeypatch.setattr(hardening, "lock_memory", lambda buffer: False)
    report = hardening.hardening_report()
    assert report["mlock"] == "unavailable"
    assert report["zeroize"] == "ok"


def test_lock_memory_returns_false_when_mlock_reports_failure(monkeypatch):
    """mlock returns -1 (not an exception) on failure; the result must be checked.

    An untyped ctypes call also truncates the pointer on 64-bit platforms, so
    the signature is declared explicitly before the call.
    """
    calls = {}

    class _FailingMlock:
        def __call__(self, addr, length):
            calls["addr"] = addr
            calls["length"] = length
            return -1

    class _Libc:
        mlock = _FailingMlock()

    def _cdll(_name, use_errno=False):
        calls["use_errno"] = use_errno
        return _Libc()

    monkeypatch.setattr(hardening.ctypes, "CDLL", _cdll)
    assert hardening.lock_memory(bytearray(b"x")) is False
    assert calls["use_errno"] is True
    assert calls["length"] == 1
    # The address is passed as c_void_p (pointer-sized), never a raw C int.
    assert isinstance(calls["addr"], hardening.ctypes.c_void_p)
    assert calls["addr"].value
