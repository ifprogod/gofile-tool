"""Process hardening: core-dump lockdown, best-effort memory locking, and key wiping.

Python cannot make secret handling perfect; these are the cheap, testable limits that
most competitors skip: no core dumps holding key material, explicit wipe of byte
buffers, and a doctor-visible report of what was applied.
"""

from __future__ import annotations

import ctypes
import os
import resource
from typing import Any

# Environment escape hatch for debugging (e.g. capturing a crash dump on purpose).
ALLOW_CORE_ENV = "GFT_ALLOW_CORE"


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def disable_core_dumps() -> str:
    """Set the hard core-dump limit to zero unless the debug escape hatch is set.

    Returns the applied mode: ``"disabled"``, ``"allowed(env)"``, or ``"unsupported"``
    when the platform refuses the setrlimit call.
    """
    if _env_flag(ALLOW_CORE_ENV):
        return "allowed(env)"
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        return "unsupported"
    return "disabled"


def harden_process() -> dict[str, Any]:
    """Apply startup hardening and return the report embedded in ``gft doctor``."""
    return {"core_dumps": disable_core_dumps()}


def zeroize(buffer: bytearray) -> None:
    """Overwrite `buffer` contents in place; empty buffers are a no-op."""
    if not buffer:
        return
    view = (ctypes.c_char * len(buffer)).from_buffer(buffer)
    ctypes.memset(view, 0, len(buffer))


def lock_memory(buffer: bytearray) -> bool:
    """Best-effort ``mlock`` of `buffer`; return whether the lock was taken."""
    if not buffer:
        return False
    view = (ctypes.c_char * len(buffer)).from_buffer(buffer)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        mlock = libc.mlock
        # Untyped ctypes converts the address to a C int, truncating pointers on
        # 64-bit platforms; declare the POSIX signature and check the result so a
        # failed lock is reported instead of silently leaving the buffer pageable.
        mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        mlock.restype = ctypes.c_int
        if mlock(ctypes.c_void_p(ctypes.addressof(view)), len(buffer)) != 0:
            return False
    except (OSError, AttributeError, ctypes.ArgumentError, TypeError):
        return False
    return True


def unlock_memory(buffer: bytearray) -> None:
    """Release a lock taken by `lock_memory`; failures are ignored."""
    if not buffer:
        return
    try:
        view = (ctypes.c_char * len(buffer)).from_buffer(buffer)
        # Mirror `lock_memory`: an untyped ctypes call truncates the 64-bit
        # address to a C int, so `munlock` would unlock the wrong address and
        # leave the pages locked until the process exits. Declare the POSIX
        # signature; a non-zero rc is reported and swallowed like any other
        # unlock failure (the buffer may already have been unmapped).
        munlock = ctypes.CDLL(None, use_errno=True).munlock
        munlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        munlock.restype = ctypes.c_int
        # A non-zero rc keeps the documented swallow-semantics: unlock failures
        # are ignored (there is nothing left to retry at this point).
        int(munlock(ctypes.c_void_p(ctypes.addressof(view)), len(buffer)))
    except (OSError, AttributeError, ctypes.ArgumentError, TypeError):
        return


def hardening_report() -> dict[str, Any]:
    """Report the live process state for ``gft doctor`` without changing it."""
    try:
        soft, _hard = resource.getrlimit(resource.RLIMIT_CORE)
        core = "disabled" if soft == 0 else "enabled"
    except (ValueError, OSError):  # pragma: no cover - platform without the limit
        core = "unknown"
    probe = bytearray(b"gft-hardening-probe")
    locked = lock_memory(probe)
    if locked:
        unlock_memory(probe)
    zeroize(probe)
    return {
        "core_dumps": core,
        "core_dumps_allowed_by_env": _env_flag(ALLOW_CORE_ENV),
        "mlock": "ok" if locked else "unavailable",
        "zeroize": "ok",
    }
