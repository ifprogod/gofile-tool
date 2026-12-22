"""Stream upload without a download link in the upload response."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool.transfers.stream_io import stream_upload


def test_stream_upload_without_a_download_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 9. stream_io.py: cached fastest URL and public=True with page=None, code=None:
    class SuNoLinkSess:
        def __enter__(self) -> SuNoLinkSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> Any:
            for _ in data:
                pass
            return SimpleNamespace(
                __enter__=lambda s: s,
                __exit__=lambda s, *a: None,
                status_code=200,
                headers={},
                json=lambda: {"status": "ok", "data": {"id": "f1", "size": 3}},
            )

    class SuNoLinkResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> SuNoLinkResp:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"status": "ok", "data": {"id": "f1", "size": 3}}

    class SuNoLinkSess2:
        def __enter__(self) -> SuNoLinkSess2:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> SuNoLinkResp:
            for _ in data:
                pass
            return SuNoLinkResp()

    su_cached = SimpleNamespace(
        token="tok",
        deadline=30.0,
        upload_region="fastest",
        _resolved_upload_url="https://upload-eu-par.gofile.io/uploadfile",
        cancel_event=None,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        remaining=lambda end: 30.0,
        set_public=lambda *a, **k: None,
        session=SuNoLinkSess2,
    )
    r_su_nl = stream_upload(su_cached, io.BytesIO(b"abc"), "a.bin", public=True)
    assert "link" not in r_su_nl
