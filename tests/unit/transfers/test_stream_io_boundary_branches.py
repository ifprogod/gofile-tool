"""Stream I/O boundaries: multipart generator, stream upload, stream download."""

from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

import gofile_tool.transfers.stream_io as stream_mod
from gofile_tool import GofileError
from gofile_tool.transfers.stream_io import (
    _multipart_chunk_generator,
    stream_download,
    stream_upload,
)
from tests.support.ctx_response import CtxResponse


def test_stream_io_boundary_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dummy_client = SimpleNamespace(
        remaining=lambda end: 30.0,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        cancel_event=None,
        upload_region="fastest",
    )

    # --- stream_io.py branches ---
    bad_text_stream: Any = SimpleNamespace(read=lambda _n: "not-bytes")
    stats_d: dict[str, Any] = {}
    gen = _multipart_chunk_generator(
        bad_text_stream, "a.bin", "tok", "fld1", dummy_client, time.monotonic() + 10, stats_d
    )
    assert b"folderId" in next(gen)
    next(gen)
    next(gen)
    with pytest.raises(GofileError):
        next(gen)

    # stream_upload: guest minting, fastest/regional URLs, RequestException, size mismatch,
    # md5 mismatch, missing md5, public=True:
    monkeypatch.setattr(
        stream_mod,
        "probe_fastest_region",
        lambda sf, timeout=4.0: ("ap-sgp", "https://upload-ap-sgp.gofile.io/uploadfile"),
    )

    def _make_su_client(resp_mode: str, region: str = "fastest") -> Any:
        class SuSess:
            def __enter__(self) -> SuSess:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def post(self, url: str, data: Any, **_: Any) -> CtxResponse:
                for _ in data:
                    pass
                if resp_mode == "net":
                    raise requests.RequestException("err")
                if resp_mode == "size":
                    return CtxResponse(
                        200, payload={"status": "ok", "data": {"id": "f1", "size": 999}}
                    )
                if resp_mode == "md5":
                    return CtxResponse(
                        200,
                        payload={"status": "ok", "data": {"id": "f1", "size": 3, "md5": "0" * 32}},
                    )
                return CtxResponse(
                    200,
                    payload={
                        "status": "ok",
                        "data": {
                            "id": "f1",
                            "size": 3,
                            "md5": "",
                            "parentFolder": "pf1",
                            "code": "sh9",
                        },
                    },
                )

        return SimpleNamespace(
            token=None,
            deadline=30.0,
            upload_region=region,
            cancel_event=None,
            limiter=SimpleNamespace(
                consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
            ),
            remaining=lambda end: 30.0,
            new_account=lambda end=None: setattr(su_holder["c"], "token", "minted"),
            set_public=lambda *a, **k: None,
            session=SuSess,
        )

    su_holder: dict[str, Any] = {}
    for mode in ("net", "size", "md5"):
        su_holder["c"] = _make_su_client(mode, region="eu-par")
        with pytest.raises(GofileError):
            stream_upload(su_holder["c"], io.BytesIO(b"abc"), "a.bin")
    su_holder["c"] = _make_su_client("ok", region="fastest")
    res_su = stream_upload(
        su_holder["c"], io.BytesIO(b"abc"), "a.bin", folder_id="pf1", public=True
    )
    assert res_su["public"] is True
    assert res_su["verified_remote"] is False

    # stream_download branches: guest mint, file_name filter, NOT_FOUND, >1 files, 429, 403,
    # overflow, truncated, MD5 mismatch:
    monkeypatch.setattr(stream_mod, "trusted_download_url", lambda u: u)
    monkeypatch.setattr(stream_mod, "_follow_redirects", lambda c, s, url, hdrs, end: s.get())

    def _make_sd_client(files: list[dict[str, Any]], resp: CtxResponse) -> Any:
        class _SdSess:
            def __enter__(self) -> _SdSess:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def get(self) -> CtxResponse:
                return resp

        c_obj: Any = SimpleNamespace(
            token=None,
            deadline=30.0,
            cancel_event=None,
            limiter=SimpleNamespace(
                consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
            ),
            remaining=lambda end: 30.0,
            walk=lambda code, password=None, _end=None: list(files),
            session=_SdSess,
        )
        c_obj.new_account = lambda end=None: setattr(c_obj, "token", "minted")
        return c_obj

    f_item = {
        "id": "1",
        "name": "one.bin",
        "size": 3,
        "md5": hashlib.md5(b"abc", usedforsecurity=False).hexdigest(),
        "link": "https://store1.gofile.io/d/1",
    }
    with pytest.raises(GofileError):
        stream_download(
            _make_sd_client([f_item], CtxResponse(200)), "c", io.BytesIO(), file_name="other.bin"
        )
    with pytest.raises(GofileError):
        stream_download(
            _make_sd_client([f_item, {"id": "2", "name": "two.bin"}], CtxResponse(200)),
            "c",
            io.BytesIO(),
        )
    for bad_r in (
        CtxResponse(429),
        CtxResponse(403),
        CtxResponse(200, chunks=[b"", b"abcd"]),
        CtxResponse(200, chunks=[b"ab"]),
        CtxResponse(200, chunks=[b"xyz"]),
    ):
        with pytest.raises(GofileError):
            stream_download(_make_sd_client([f_item], bad_r), "c", io.BytesIO())
