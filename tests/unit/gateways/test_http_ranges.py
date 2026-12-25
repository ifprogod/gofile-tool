"""HTTP Range header parsing bounds."""

from __future__ import annotations

import pytest

from gofile_tool.gateways import http_ranges


def test_parse_http_range_bounds() -> None:
    assert http_ranges.parse_http_range(None, 100) is None
    assert http_ranges.parse_http_range("bytes=0-9", 100) == (0, 9)
    assert http_ranges.parse_http_range("bytes=10-", 100) == (10, 99)
    assert http_ranges.parse_http_range("bytes=10-999", 100) == (10, 99)
    assert http_ranges.parse_http_range("bytes=-20", 100) == (80, 99)
    assert http_ranges.parse_http_range(" bytes=0-9 ", 100) == (0, 9)

    for bad in ("items=0-9", "bytes=-", "bytes=abc", "bytes=0-9,20-29"):
        with pytest.raises(ValueError):
            http_ranges.parse_http_range(bad, 100)

    with pytest.raises(ValueError):
        http_ranges.parse_http_range("bytes=0-9", 0)
    with pytest.raises(ValueError):
        http_ranges.parse_http_range("bytes=-0", 100)
    with pytest.raises(ValueError):
        http_ranges.parse_http_range("bytes=100-200", 100)
    with pytest.raises(ValueError):
        http_ranges.parse_http_range("bytes=50-10", 100)
