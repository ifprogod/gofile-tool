"""Upload regions: fastest-region probe and the cached upload URL."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from gofile_tool.transfers.upload_regions import probe_fastest_region


def test_probe_fastest_region_and_cached_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    delays = {"eu-par": 0.05, "na-phx": 0.01}

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def options(self, url: str, timeout: float = 1.0, allow_redirects: bool = False) -> Any:
            import time

            for region, d in delays.items():
                if region in url:
                    time.sleep(d)
                    break
            else:
                time.sleep(0.08)
            resp = MagicMock()
            resp.status_code = 200
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = None
            return resp

    region, url = probe_fastest_region(FakeSession, timeout=2.0)
    assert region == "na-phx"
    assert "upload-na-phx.gofile.io" in url
