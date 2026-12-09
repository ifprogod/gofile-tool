"""Pack upload branches: cached upload URL, concurrent worker failures, truncated source."""

from __future__ import annotations

import io
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import gofile_tool.transfers.pack as pack_mod
from gofile_tool import GofileError
from gofile_tool.transfers.pack import _resolve_upload_url, pack_upload


def test_resolve_upload_url_returns_the_cached_region(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 8. pack.py: cached fastest URL (93->98), explicit folder_id (220->224), truncated rfh in fallback (270),
    # and 2 concurrent failing workers (290->exit):
    cached_c = SimpleNamespace(
        upload_region="fastest", _resolved_upload_url="https://upload-ap-sgp.gofile.io/uploadfile"
    )
    assert (
        _resolve_upload_url(cached_c, time.monotonic() + 10)
        == "https://upload-ap-sgp.gofile.io/uploadfile"
    )


def test_pack_upload_concurrent_failures_and_truncated_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    monkeypatch.setattr(pack_mod.send, "MIN_CHUNK_BYTES", 2)
    p_src = tmp_path / "p_src.bin"
    p_src.write_bytes(b"abcd")

    class TwoFailPackClient:
        token = "tok"
        deadline = 30.0

        def manage(self, op: str, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"id": "packfld"}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            time.sleep(0.02)
            raise GofileError("NETWORK_ERROR", "both fail")

    with pytest.raises(GofileError):
        pack_upload(TwoFailPackClient(), p_src, folder_id="parentfld", chunk_size=2, workers=2)

    # Truncated source during fallback temp-part copy (line 270):
    orig_open_source = pack_mod.open_source
    open_calls = {"n": 0}

    class EmptyAfterFirstOpen:
        def __init__(self, fh: Any) -> None:
            self._fh = fh

        def __enter__(self) -> Any:
            open_calls["n"] += 1
            if open_calls["n"] == 1:
                return self._fh.__enter__()
            self._fh.__enter__()
            return io.BytesIO(b"")

        def __exit__(self, *a: object) -> None:
            self._fh.__exit__(*a)

    monkeypatch.setattr(
        pack_mod.download, "open_source", lambda path: EmptyAfterFirstOpen(orig_open_source(path))
    )
    monkeypatch.setattr(
        pack_mod.transport, "open_source", lambda path: EmptyAfterFirstOpen(orig_open_source(path))
    )
    monkeypatch.setattr(
        pack_mod.send, "open_source", lambda path: EmptyAfterFirstOpen(orig_open_source(path))
    )
    with pytest.raises(GofileError) as tr_err:
        pack_upload(TwoFailPackClient(), p_src, folder_id="parentfld", chunk_size=4, workers=1)
    assert tr_err.value.code == "INTEGRITY_ERROR"
    monkeypatch.undo()
