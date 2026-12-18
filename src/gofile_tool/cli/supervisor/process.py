"""Process tree termination, stderr capture, and termination guards."""

import os
import signal
import subprocess  # nosec B404  # deadline and process-tree supervision require subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import NoReturn, Union


def windows_taskkill_path() -> str:
    """Resolve taskkill from the OS system directory, never the current PATH."""
    import ctypes
    import ntpath

    # Access this Windows-only attribute with getattr because other platform stubs omit it.
    kernel32 = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
    get_directory = kernel32.GetSystemDirectoryW
    get_directory.argtypes = [ctypes.POINTER(ctypes.c_wchar), ctypes.c_uint]
    get_directory.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    count = get_directory(buffer, len(buffer))
    if not count or count >= len(buffer) or not ntpath.isabs(buffer.value):
        raise OSError("Cannot determine Windows system directory")
    return ntpath.join(buffer.value, "taskkill.exe")


def terminate_tree(proc: subprocess.Popen[str]) -> None:
    """Kill the worker process tree and reap it."""
    if os.name == "posix":
        # Access POSIX-only attributes with getattr because Windows type stubs omit them.
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    else:
        # Use taskkill /T to stop descendants, not unrelated Tor or browser services.
        try:
            subprocess.run(
                [windows_taskkill_path(), "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                shell=False,  # nosec B603  # system-directory taskkill and child PID only
                timeout=10,
            )
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
        return
    proc.communicate()


def stderr_tail(stderr: Union[bytes, str, None], limit: int = 500) -> str:
    """Return at most the last `limit` characters of captured worker stderr."""
    if not stderr:
        return ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    return stderr.strip()[-limit:]


@contextmanager
def termination_guard() -> Iterator[None]:
    """Convert POSIX SIGTERM to cancellation while supervising a worker.

    Signal handlers belong to the main thread, so library callers in other threads keep the process
    owner's signal policy; the CLI always runs in main.
    """
    if os.name != "posix" or threading.current_thread() is not threading.main_thread():
        yield
        return

    def interrupt(signum: int, frame: object) -> NoReturn:
        """Raise `KeyboardInterrupt` so a SIGTERM unwinds like Ctrl-C."""
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
