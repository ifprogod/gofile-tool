"""Upload regions: fallback when every region fails, and the cached fastest region."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile
from gofile_tool.transfers.upload_regions import probe_fastest_region
from tests.support.ctx_response import CtxResponse


def test_probe_fastest_region_falls_back_and_upload_caches_the_region(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # probe_fastest_region when all regions return >=500:
    class BadSess:
        def __enter__(self) -> BadSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def options(self, *_: Any, **__: Any) -> CtxResponse:
            return CtxResponse(status_code=502)

    region, url = probe_fastest_region(BadSess, timeout=0.5)
    assert region == "auto"
    assert url == "https://upload.gofile.io/uploadfile"

    # upload() with upload_region="fastest" + caching:
    f = tmp_path / "hello.bin"
    raw = b"hello-world"
    f.write_bytes(raw)
    md5_hex = hashlib.md5(raw, usedforsecurity=False).hexdigest()
    cf = Gofile(token="tok", auth_mode="api", upload_region="fastest")
    probed = {"calls": 0}

    def fake_probe(*_: Any, **__: Any) -> tuple[str, str]:
        probed["calls"] += 1
        return "ap-sgp", "https://upload-ap-sgp.gofile.io/uploadfile"

    monkeypatch.setattr("gofile_tool.transfers.upload.probe_fastest_region", fake_probe)

    class UpSess:
        def __enter__(self) -> UpSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> CtxResponse:
            assert url == "https://upload-ap-sgp.gofile.io/uploadfile"
            while data.read(65536):
                pass
            return CtxResponse(
                200,
                payload={
                    "status": "ok",
                    "data": {
                        "id": "fid1",
                        "name": "hello.bin",
                        "size": len(raw),
                        "md5": md5_hex,
                        "downloadPage": "https://gofile.io/d/sh1",
                        "code": "sh1",
                    },
                },
            )

    monkeypatch.setattr(cf, "session", UpSess)
    assert cf.upload(f)["file_id"] == "fid1"
    assert cf.upload(f)["file_id"] == "fid1"
    assert probed["calls"] == 1
