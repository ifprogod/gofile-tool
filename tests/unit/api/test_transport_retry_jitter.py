"""Retry jitter remains bounded and uses OS-backed randomness."""

from types import SimpleNamespace
from unittest.mock import Mock

from gofile_tool.api import transport


def test_retry_jitter_uses_os_randomness_and_retains_bounds(monkeypatch):
    random_number = Mock(return_value=2**52)
    monkeypatch.setattr(
        transport.client, "secrets", SimpleNamespace(randbelow=random_number), raising=False
    )
    sleep = Mock()
    monkeypatch.setattr(transport.time, "sleep", sleep)
    monkeypatch.setattr(transport.time, "monotonic", lambda: 100.0)
    transport.Transport().pause(1, 200.0)
    random_number.assert_called_once_with(2**53)
    sleep.assert_called_once_with(2.5)
