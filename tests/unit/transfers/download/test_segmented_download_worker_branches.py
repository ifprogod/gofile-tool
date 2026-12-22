"""Segmented download worker: segment count, full-body fallback, retries, worker errors."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

import gofile_tool.transfers.download_worker as dw_mod
from gofile_tool import Gofile, GofileError
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.download_worker import _transfer_segmented
from tests.support.ctx_response import CtxResponse


def test_download_rejects_zero_segments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = Gofile(token="tok", auth_mode="api")
    with pytest.raises(GofileError):
        c.download("abc", tmp_path, segments=0)


def test_segmented_transfer_single_segment_and_full_body_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 4)
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    monkeypatch.setattr(
        dw_mod.transfer, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )

    def _make_client(get_fn: Any, retries: int = 0) -> Any:
        class Sess:
            def __enter__(self) -> Sess:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def get(self, headers: dict[str, str]) -> Any:
                return get_fn(headers)

        return SimpleNamespace(
            token="tok",
            retries=retries,
            cancel_event=None,
            limiter=SimpleNamespace(
                consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
            ),
            remaining=lambda end: 30.0,
            pause=lambda *a, **k: None,
            session=Sess,
        )

    # 1. segments=1 returns False immediately:
    with SafeStore(tmp_path, {"name": "s0.bin"}) as st0:
        assert (
            _transfer_segmented(
                _make_client(lambda h: None), st0, "u", 16, 1, time.monotonic() + 30
            )
            is False
        )

    # 2. HTTP 200 full-body fallback success, overflow, and truncated:
    with SafeStore(tmp_path, {"name": "s200.bin"}) as st200:
        assert (
            _transfer_segmented(
                _make_client(lambda h: CtxResponse(200, chunks=[b"", b"1234567890"])),
                st200,
                "u",
                10,
                2,
                time.monotonic() + 30,
            )
            is True
        )

    with SafeStore(tmp_path, {"name": "s200_over.bin"}) as st_over:
        with pytest.raises(GofileError):
            _transfer_segmented(
                _make_client(lambda h: CtxResponse(200, chunks=[b"x" * 12])),
                st_over,
                "u",
                10,
                2,
                time.monotonic() + 30,
            )

    with SafeStore(tmp_path, {"name": "s200_short.bin"}) as st_short:
        with pytest.raises(GofileError):
            _transfer_segmented(
                _make_client(lambda h: CtxResponse(200, chunks=[b"123"])),
                st_short,
                "u",
                10,
                2,
                time.monotonic() + 30,
            )


def test_segmented_transfer_retry_and_worker_error_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 4)
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )
    monkeypatch.setattr(
        dw_mod.transfer, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )

    def _make_client(get_fn: Any, retries: int = 0) -> Any:
        class Sess:
            def __enter__(self) -> Sess:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def get(self, headers: dict[str, str]) -> Any:
                return get_fn(headers)

        return SimpleNamespace(
            token="tok",
            retries=retries,
            cancel_event=None,
            limiter=SimpleNamespace(
                consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
            ),
            remaining=lambda end: 30.0,
            pause=lambda *a, **k: None,
            session=Sess,
        )

    # 3. Retry on 429 + RequestException then succeed on 206, plus 403 denied, range mismatch,
    # segment overflow, segment truncated, and multi-worker sibling error skip:
    state = {"n": 0}

    def retry_then_206(hdrs: dict[str, str]) -> CtxResponse:
        state["n"] += 1
        if state["n"] == 1:
            return CtxResponse(429, headers={"Retry-After": "0"})
        if state["n"] == 2:
            raise requests.RequestException("net blip")
        rng = hdrs["Range"].split("=")[1]
        lo, hi = (int(x) for x in rng.split("-"))
        return CtxResponse(
            206,
            headers={"Content-Range": f"bytes {lo}-{hi}/12"},
            chunks=[b"", b"a" * (hi - lo + 1)],
        )

    with SafeStore(tmp_path, {"name": "s_retry.bin"}) as st_ret:
        assert (
            _transfer_segmented(
                _make_client(retry_then_206, retries=2), st_ret, "u", 12, 3, time.monotonic() + 30
            )
            is True
        )

    for bad_fn in (
        lambda h: CtxResponse(403),
        lambda h: CtxResponse(206, headers={"Content-Range": "bytes 0-1/10"}, chunks=[b"ab"]),
        lambda h: CtxResponse(206, headers={"Content-Range": "bytes 0-4/10"}, chunks=[b"abcdef"]),
        lambda h: CtxResponse(206, headers={"Content-Range": "bytes 0-4/10"}, chunks=[b"ab"]),
    ):
        with SafeStore(tmp_path, {"name": f"bad_{id(bad_fn)}.bin"}) as stb:
            with pytest.raises(GofileError):
                _transfer_segmented(_make_client(bad_fn), stb, "u", 10, 2, time.monotonic() + 30)

    # Worker sibling error + skip when segments=4 (ranges 1 & 2 synchronize via barrier, range 3 skips):
    import contextlib as _ctxlib
    import threading as _wth

    w_barrier = _wth.Barrier(2)

    def fail_worker_ranges(hdrs: dict[str, str]) -> CtxResponse:
        rng = hdrs["Range"].split("=")[1]
        lo, hi = (int(x) for x in rng.split("-"))
        if lo == 0:
            return CtxResponse(
                206, headers={"Content-Range": f"bytes {lo}-{hi}/16"}, chunks=[b"a" * (hi - lo + 1)]
            )
        if lo in (4, 8):
            with _ctxlib.suppress(Exception):
                w_barrier.wait(timeout=0.5)
        else:
            time.sleep(0.05)
        raise GofileError("ACCESS_DENIED", "boom")

    with SafeStore(tmp_path, {"name": "wfail.bin"}) as st_wf:
        with pytest.raises(GofileError):
            _transfer_segmented(
                _make_client(fail_worker_ranges), st_wf, "u", 16, 4, time.monotonic() + 10
            )


def test_transfer_one_integrity_and_collision_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 4)

    # transfer_one post-segmented bad MD5 & destination race collision & fallback False:
    c_full = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(dw_mod.http, "trusted_download_url", lambda link: link)
    monkeypatch.setattr(dw_mod.transfer, "trusted_download_url", lambda link: link)

    def _write_bad_part(
        self: Any, store: SafeStore, url: str, size: int, segs: int, end: float
    ) -> bool:
        with store.open(".part", "wb") as f:
            f.write(b"0123456789")
        return True

    monkeypatch.setattr(dw_mod.transfer, "_transfer_segmented", _write_bad_part)
    r_bad_md5 = dw_mod.transfer_one(
        c_full,
        {
            "id": "id1",
            "name": "badmd5.bin",
            "size": 10,
            "md5": "0" * 32,
            "link": "https://store1.gofile.io/download/web/1/a",
        },
        tmp_path,
        True,
        segments=2,
    )
    assert r_bad_md5["ok"] is False
    assert r_bad_md5["error"]["code"] == "INTEGRITY_ERROR"

    good_payload = b"0123456789"
    good_md5 = hashlib.md5(good_payload, usedforsecurity=False).hexdigest()

    def seg_with_race(
        self: Any, store: SafeStore, url: str, size: int, segs: int, end: float
    ) -> bool:
        with store.open(".part", "wb") as f:
            f.write(good_payload)
        (tmp_path / "race.bin").write_bytes(b"appeared!")
        return True

    monkeypatch.setattr(dw_mod.transfer, "_transfer_segmented", seg_with_race)
    r_race = dw_mod.transfer_one(
        c_full,
        {
            "id": "id2",
            "name": "race.bin",
            "size": 10,
            "md5": good_md5,
            "link": "https://store1.gofile.io/download/web/1/b",
        },
        tmp_path,
        True,
        segments=2,
    )
    assert r_race["ok"] is False
    assert r_race["error"]["code"] == "COLLISION"


def test_segmented_adaptive_starts_the_deadline_after_both_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adaptive path must start its segment budget inside `fetch_range`.

    The scheduler slot and the AIMD controller slot are both granted before
    the function runs; pre-computing the deadline would let a queued worker
    burn its whole budget while waiting.
    """
    monkeypatch.setattr(dw_mod.segmented, "MIN_SEGMENT_SIZE", 4)
    monkeypatch.setattr(
        dw_mod.segmented, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
    )

    def _ok(headers: dict[str, str]) -> CtxResponse:
        rng = headers["Range"].split("=")[1]
        lo, hi = (int(x) for x in rng.split("-"))
        return CtxResponse(
            206,
            headers={"Content-Range": f"bytes {lo}-{hi}/12"},
            chunks=[b"a" * (hi - lo + 1)],
        )

    class Sess:
        def __enter__(self) -> Sess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def get(self, headers: dict[str, str]) -> Any:
            return _ok(headers)

    client = SimpleNamespace(
        token="tok",
        retries=0,
        cancel_event=None,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        remaining=lambda end: 30.0,
        pause=lambda *a, **k: None,
        session=Sess,
    )
    with SafeStore(tmp_path, {"name": "adaptive.bin"}) as store:
        assert (
            _transfer_segmented(
                client,
                store,
                "u",
                12,
                3,
                time.monotonic() + 30,
                adaptive_schedule=True,
            )
            is True
        )
