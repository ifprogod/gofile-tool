"""Pack boundaries: upload URL, slice streams, zero-disk uploads, upload/download errors."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

import gofile_tool.transfers.pack as pack_mod
from gofile_tool import Gofile, GofileError
from gofile_tool.filesystem.source import identity, open_source
from gofile_tool.transfers.pack import (
    MANIFEST_SUFFIX,
    _can_stream_directly,
    _resolve_upload_url,
    _SliceStream,
    _upload_bytes_zero_disk,
    _upload_slice_zero_disk,
    pack_download,
    pack_upload,
)
from tests.support.ctx_response import CtxResponse


def test_pack_upload_url_and_stream_gating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # --- pack.py branches ---
    f_slice = tmp_path / "slice.bin"
    f_slice.write_bytes(b"abcdef")
    dummy_client = SimpleNamespace(
        remaining=lambda end: 30.0,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        cancel_event=None,
        upload_region="fastest",
    )
    monkeypatch.setattr(
        pack_mod.transport,
        "probe_fastest_region",
        lambda sf, timeout=4.0: ("eu-par", "https://upload-eu-par.gofile.io/uploadfile"),
    )
    dummy_client.session = lambda: None
    assert _resolve_upload_url(dummy_client, time.monotonic() + 10).endswith("uploadfile")
    assert _resolve_upload_url(
        SimpleNamespace(upload_region="eu-par"), time.monotonic() + 10
    ).endswith("uploadfile")

    # _can_stream_directly with instance-patched upload & custom class:
    c_inst = Gofile(token="tok", auth_mode="api")
    c_inst.upload = lambda *a, **k: {}  # type: ignore[method-assign]
    assert _can_stream_directly(c_inst) is False
    assert _can_stream_directly(SimpleNamespace()) is False


def test_pack_slice_stream_and_zero_disk_upload_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    f_slice = tmp_path / "slice.bin"
    f_slice.write_bytes(b"abcdef")
    dummy_client = SimpleNamespace(
        remaining=lambda end: 30.0,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        cancel_event=None,
        upload_region="fastest",
    )
    monkeypatch.setattr(
        pack_mod.transport,
        "probe_fastest_region",
        lambda sf, timeout=4.0: ("eu-par", "https://upload-eu-par.gofile.io/uploadfile"),
    )
    dummy_client.session = lambda: None

    with open_source(f_slice) as fh:
        snap = identity(fh)
        ss = _SliceStream(fh, 0, 6, snap, dummy_client, time.monotonic() + 10)
        assert ss.read(10) == b"abcdef"
        assert ss.read(10) == b""
        # Truncated source during slice read:
        ss_trunc = _SliceStream(fh, 6, 4, snap, dummy_client, time.monotonic() + 10)
        with pytest.raises(GofileError):
            ss_trunc.read(4)

    # _upload_slice_zero_disk & _upload_bytes_zero_disk network/size/md5 errors:
    class ErrSess:
        def __init__(self, mode: str) -> None:
            self.mode = mode

        def __enter__(self) -> ErrSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def post(self, url: str, data: Any, **_: Any) -> CtxResponse:
            if hasattr(data, "read"):
                while data.read(65536):
                    pass
            if self.mode == "net":
                raise requests.RequestException("boom")
            if self.mode == "size":
                return CtxResponse(
                    200,
                    payload={"status": "ok", "data": {"id": "p1", "size": 999, "md5": "0" * 32}},
                )
            return CtxResponse(
                200, payload={"status": "ok", "data": {"id": "p1", "size": 6, "md5": "f" * 32}}
            )

    for m in ("net", "size", "md5"):
        ec = SimpleNamespace(
            token="tok",
            upload_region="auto",
            remaining=lambda end: 30.0,
            limiter=SimpleNamespace(
                consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
            ),
            cancel_event=None,
            session=lambda m=m: ErrSess(m),
        )
        with pytest.raises(GofileError):
            _upload_slice_zero_disk(ec, f_slice, "p0", 0, 6, "fld", time.monotonic() + 30)
    ec_net = SimpleNamespace(
        token="tok",
        upload_region="auto",
        remaining=lambda end: 30.0,
        session=lambda: ErrSess("net"),
    )
    with pytest.raises(GofileError):
        _upload_bytes_zero_disk(ec_net, b"{}", "m.json", "fld", time.monotonic() + 30)


def test_pack_upload_validation_and_chunk_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    f_slice = tmp_path / "slice.bin"
    f_slice.write_bytes(b"abcdef")
    dummy_client = SimpleNamespace(
        remaining=lambda end: 30.0,
        limiter=SimpleNamespace(
            consume=lambda *a, **k: None, read_size=lambda default=1 << 20: default
        ),
        cancel_event=None,
        upload_region="fastest",
    )
    monkeypatch.setattr(
        pack_mod.transport,
        "probe_fastest_region",
        lambda sf, timeout=4.0: ("eu-par", "https://upload-eu-par.gofile.io/uploadfile"),
    )
    dummy_client.session = lambda: None

    # pack_upload validation, 0-byte fallback client, public=True, worker error skip, and truncation:
    with pytest.raises(GofileError):
        pack_upload(dummy_client, f_slice, chunk_size=10)
    with pytest.raises(GofileError):
        pack_upload(dummy_client, f_slice, workers=0)
    with pytest.raises(GofileError):
        pack_upload(dummy_client, tmp_path / "no_file.bin")

    zero_file = tmp_path / "zero.bin"
    zero_file.write_bytes(b"")

    class FallbackPackClient:
        token: str | None = None
        deadline = 30.0

        def new_account(self) -> None:
            self.token = "minted"

        def manage(self, op: str, *_: Any, **__: Any) -> dict[str, Any]:
            if op == "account":
                return {"data": {"rootFolder": "rootfld"}}
            return {"data": {"id": "packfld"}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            return {
                "file_id": "uf1",
                "md5": hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest(),
            }

        def set_public(self, _fid: str) -> None:
            return None

        def info(self, _fid: str) -> dict[str, Any]:
            return {"data": {"code": ""}}

    pu0 = pack_upload(FallbackPackClient(), zero_file, public=True)
    assert pu0["part_count"] == 1

    # Multi-part error skip in pack_upload:
    monkeypatch.setattr(pack_mod.upload, "MIN_CHUNK_BYTES", 2)
    big_p = tmp_path / "bigp.bin"
    big_p.write_bytes(b"01234567")

    class FailingPackClient(FallbackPackClient):
        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            if "000000" in path.name:
                raise GofileError("NETWORK_ERROR", "part0 failed")
            time.sleep(0.02)
            return {"file_id": "uf", "md5": "0" * 32}

    with pytest.raises(GofileError):
        pack_upload(FailingPackClient(), big_p, chunk_size=2, workers=2)
    monkeypatch.undo()


def test_pack_download_manifest_and_collision_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    # pack_download error branches (bad manifest, missing part, corrupt part, full SHA mismatch):
    for m_obj, parts_files in (
        (None, []),  # 0 manifests
        ({"pack_version": 99, "original_name": "x.bin", "parts": []}, []),
        ({"pack_version": 1, "original_name": "x.bin", "parts": "bad"}, []),
        (
            {
                "pack_version": 1,
                "original_name": "x.bin",
                "total_size": 3,
                "sha256": hashlib.sha256(b"abc").hexdigest(),
                "parts": [
                    {
                        "name": "missing.part",
                        "offset": 0,
                        "size": 3,
                        "sha256": hashlib.sha256(b"abc").hexdigest(),
                    }
                ],
            },
            [],
        ),
        (
            {
                "pack_version": 1,
                "original_name": "x.bin",
                "total_size": 3,
                "sha256": hashlib.sha256(b"abc").hexdigest(),
                "parts": [{"name": "p0", "offset": 0, "size": 3, "sha256": "0" * 64}],
            },
            [("p0", b"abc")],
        ),
        (
            {
                "pack_version": 1,
                "original_name": "x.bin",
                "total_size": 3,
                "sha256": "f" * 64,
                "parts": [
                    {
                        "name": "p0",
                        "offset": 0,
                        "size": 3,
                        "sha256": hashlib.sha256(b"abc").hexdigest(),
                    }
                ],
            },
            [("p0", b"abc")],
        ),
    ):

        class PdlClient:
            def __init__(self, mo: Any, pf: list[tuple[str, bytes]]) -> None:
                self.mo = mo
                self.pf = pf

            def download(self, _c: str, staging: Path, **_: Any) -> list[dict[str, Any]]:
                if self.mo is not None:
                    (staging / f"x{MANIFEST_SUFFIX}").write_text(
                        json.dumps(self.mo), encoding="utf-8"
                    )
                for n, data in self.pf:
                    (staging / n).write_bytes(data)
                return [{"ok": True}]

        with pytest.raises(GofileError):
            pack_download(PdlClient(m_obj, parts_files), "c", tmp_path / "pdl_out")

    # Destination collision & download failure in pack_download:
    col_dir = tmp_path / "pdl_col"
    col_dir.mkdir()
    (col_dir / "x.bin").write_bytes(b"1")
    with pytest.raises(GofileError):
        pack_download(
            SimpleNamespace(
                download=lambda _c, st, **kw: (
                    (st / f"x{MANIFEST_SUFFIX}").write_text(
                        json.dumps({"pack_version": 1, "original_name": "x.bin", "parts": []}),
                        encoding="utf-8",
                    )
                    and [{"ok": True}]
                )
            ),
            "c",
            col_dir,
        )
    with pytest.raises(GofileError):
        pack_download(SimpleNamespace(download=lambda *a, **k: [{"ok": False}]), "c", tmp_path)
