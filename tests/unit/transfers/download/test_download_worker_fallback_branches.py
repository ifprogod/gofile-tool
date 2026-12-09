"""Download worker falls back to a single response when segmentation is unavailable."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

import gofile_tool.transfers.download_worker as dw_mod
from gofile_tool import Gofile


def test_download_worker_falls_back_to_a_single_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 7. download_worker.py: segments=2 where _transfer_segmented returns False -> single-stream fallback (380->396):
    payload_dw = b"0123456789"
    md5_dw = hashlib.md5(payload_dw, usedforsecurity=False).hexdigest()
    c_dw = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(dw_mod.http, "trusted_download_url", lambda u: u)
    monkeypatch.setattr(dw_mod.transfer, "trusted_download_url", lambda u: u)
    monkeypatch.setattr(dw_mod.transfer, "_transfer_segmented", lambda *a, **k: False)

    class SingleResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self) -> SingleResp:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def iter_content(self, _sz: int) -> Any:
            return iter([payload_dw])

    monkeypatch.setattr(dw_mod.segmented, "_follow_redirects", lambda *a, **k: SingleResp())
    monkeypatch.setattr(dw_mod.transfer, "_follow_redirects", lambda *a, **k: SingleResp())
    r_fb = dw_mod.transfer_one(
        c_dw,
        {
            "id": "dw1",
            "name": "fb.bin",
            "size": len(payload_dw),
            "md5": md5_dw,
            "link": "https://store1.gofile.io/d/1",
        },
        tmp_path,
        True,
        segments=2,
    )
    assert r_fb["ok"] is True
    monkeypatch.undo()
