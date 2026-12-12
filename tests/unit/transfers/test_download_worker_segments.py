"""Download worker: resumable segment bitmap and bitmap validation."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers import download_worker
from gofile_tool.transfers.limiter import BandwidthLimiter


def test_download_worker_resumable_segment_bitmap(tmp_path: Path) -> None:
    payload = os.urandom(2 * 1024 * 1024 + 500)
    md5_hex = hashlib.md5(payload, usedforsecurity=False).hexdigest()
    url = "https://store2.gofile.io/download/f1/big.bin"

    calls = {"seg1_fail_once": True, "seg0_requests": 0}

    class SegClient:
        deadline = 60.0
        token = "tok"
        retries = 0
        limiter = BandwidthLimiter(0)
        cancel_event = None

        def remaining(self, end: float) -> float:
            return 30.0

        def pause(self, attempt: int, end: float, retry_after: str | None = None) -> None:
            return None

        def session(self) -> Any:
            class R:
                def __init__(self, code: int, body: bytes, hdrs: dict[str, str]) -> None:
                    self.status_code = code
                    self._body = body
                    self.headers = hdrs

                def __enter__(self) -> "R":
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def close(self) -> None:
                    pass

                def iter_content(self, chunk_size: int = 65536) -> Any:
                    yield self._body

            class S:
                def __enter__(self) -> "S":
                    return self

                def __exit__(self, *args: object) -> None:
                    pass

                def get(self, u: str, headers: dict[str, str], **kw: Any) -> R:
                    lo_s, hi_s = headers["Range"][6:].split("-", 1)
                    lo, hi = int(lo_s), int(hi_s)
                    if lo == 0:
                        calls["seg0_requests"] += 1
                    elif calls["seg1_fail_once"]:
                        calls["seg1_fail_once"] = False
                        return R(503, b"", {})
                    sl = payload[lo : hi + 1]
                    return R(206, sl, {"Content-Range": f"bytes {lo}-{hi}/{len(payload)}"})

            return S()

    fmeta = {
        "id": "f1",
        "name": "big.bin",
        "size": len(payload),
        "md5": md5_hex,
        "link": url,
        "canAccess": True,
    }
    client = SegClient()
    # The first attempt fails on segment 1 after persisting segment 0 in `.part.gftseg`.
    res1 = download_worker.transfer_one(
        client, fmeta, tmp_path, verify=True, segments=2, resume_segments=True
    )
    assert res1["ok"] is False
    assert calls["seg0_requests"] == 1

    # The second attempt verifies segment 0 from `.part.gftseg` without re-requesting bytes 0..
    res2 = download_worker.transfer_one(
        client, fmeta, tmp_path, verify=True, segments=2, resume_segments=True
    )
    assert res2["ok"] is True
    assert calls["seg0_requests"] == 1
    assert (tmp_path / "big.bin").read_bytes() == payload


def test_download_worker_bitmap_validation(tmp_path: Path) -> None:
    size = 32
    ranges = [(0, 9), (10, 19)]
    store = SafeStore(tmp_path, {"name": "f.bin"})
    with store:
        fd = store.open_rw_fd(".part")
        try:
            os.ftruncate(fd, size)
            os.pwrite(fd, b"0123456789" * 3 + b"Z", 0)
            # Corrupt bitmap payload -> ignored.
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(b"{not json")
            assert download_worker._load_verified_bitmap(store, fd, size, ranges) == {}

            # Structurally valid but mismatching bitmap -> ignored.
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(
                    json.dumps({"size": 999, "ranges": [[0, 9], [10, 19]], "done": {}}).encode()
                )
            assert download_worker._load_verified_bitmap(store, fd, size, ranges) == {}

            # Unknown keys, out-of-range indices and wrong digests are skipped.
            good = hashlib.sha256(b"0123456789").hexdigest()
            with store.open(".part.gftseg", "wb") as fh:
                fh.write(
                    json.dumps(
                        {
                            "size": size,
                            "ranges": [[0, 9], [10, 19]],
                            "done": {"x": good, "9": good, "0": "0" * 64, "1": good},
                        }
                    ).encode()
                )
            verified = download_worker._load_verified_bitmap(store, fd, size, ranges)
            assert verified == {"1": good}
        finally:
            os.close(fd)
