"""Comprehensive boundary and rejection coverage for 0.2.3 transfer engines and extended CLI."""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import struct
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

import gofile_tool.transfers.crypto as crypto_mod
import gofile_tool.transfers.download_worker as dw_mod
import gofile_tool.transfers.pack as pack_mod
import gofile_tool.transfers.stream_io as stream_mod
import gofile_tool.transfers.sync as sync_mod
from gofile_tool import Gofile, GofileError
from gofile_tool.cli import engine
from gofile_tool.filesystem.source import identity, open_source
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.archive import (
    SafeTarExtractor,
    _safe_tar_member_rel,
    archive_download,
    archive_upload,
    build_deterministic_targz,
)
from gofile_tool.transfers.crypto import (
    MAGIC,
    NONCE_LEN,
    SALT_LEN,
    decrypt_file,
    decrypt_stream,
    encrypt_file,
    encrypt_stream,
)
from gofile_tool.transfers.download_worker import _transfer_segmented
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
from gofile_tool.transfers.stream_io import (
    _multipart_chunk_generator,
    stream_download,
    stream_upload,
)
from gofile_tool.transfers.sync import sync_pull, sync_push
from gofile_tool.transfers.upload_plan import plan_upload
from gofile_tool.transfers.upload_regions import probe_fastest_region


class _CtxResp:
    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._payload = payload or {}
        self._chunks = chunks or []

    def __enter__(self) -> _CtxResp:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload

    def iter_content(self, _sz: int = 1 << 20) -> Any:
        return iter(self._chunks)


def test_download_upload_plan_regions_and_fastest_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Gofile(token="tok", auth_mode="api")
    with pytest.raises(GofileError):
        c.download("abc", tmp_path, segments=0)

    # Nested empty directory under --include filter:
    src = tmp_path / "plan_src"
    (src / "a" / "b" / "empty").mkdir(parents=True)
    (src / "keep.jpg").write_bytes(b"img")
    plan = plan_upload(src, recursive=True, include="*.jpg")
    assert "a" in plan["directories"]
    assert "a/b" in plan["directories"]
    assert "a/b/empty" in plan["directories"]

    # probe_fastest_region when all regions return >=500:
    class BadSess:
        def __enter__(self) -> BadSess:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def options(self, *_: Any, **__: Any) -> _CtxResp:
            return _CtxResp(status_code=502)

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

        def post(self, url: str, data: Any, **_: Any) -> _CtxResp:
            assert url == "https://upload-ap-sgp.gofile.io/uploadfile"
            while data.read(65536):
                pass
            return _CtxResp(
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


def test_crypto_all_error_and_collision_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GofileError):
        encrypt_stream(io.BytesIO(b"x"), io.BytesIO(), "")

    # Simulate missing cryptography dependency:
    real_import = builtins.__import__

    def deny_crypto(name: str, *a: Any, **k: Any) -> Any:
        if name.startswith("cryptography"):
            raise ImportError("no cryptography")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", deny_crypto)
    with pytest.raises(GofileError) as ie2:
        crypto_mod._require_aesgcm(b"0" * 32)
    assert ie2.value.code == "INVALID_INPUT"
    monkeypatch.undo()

    # Multi-chunk stream (> FRAME_PLAIN_BYTES) + decrypt error cases:
    monkeypatch.setattr(crypto_mod, "FRAME_PLAIN_BYTES", 8)
    sink = io.BytesIO()
    encrypt_stream(io.BytesIO(b"0123456789abcdef!"), sink, "pw")
    valid_ct = sink.getvalue()
    out = io.BytesIO()
    stats = decrypt_stream(io.BytesIO(valid_ct), out, "pw")
    assert out.getvalue() == b"0123456789abcdef!"
    assert stats["chunks"] == 3

    # Bad magic:
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(b"BAD"), io.BytesIO(), "pw")
    # Header only (missing final tag):
    hdr_len = len(MAGIC) + SALT_LEN + NONCE_LEN
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(valid_ct[:hdr_len]), io.BytesIO(), "pw")
    # Partial 2-byte frame length:
    with pytest.raises(GofileError):
        decrypt_stream(io.BytesIO(valid_ct[:hdr_len] + b"\x00\x01"), io.BytesIO(), "pw")
    # Invalid ct_len < 16:
    with pytest.raises(GofileError):
        decrypt_stream(
            io.BytesIO(valid_ct[:hdr_len] + struct.pack(">I", 4) + b"abcd"), io.BytesIO(), "pw"
        )
    # Truncated ciphertext frame:
    with pytest.raises(GofileError):
        decrypt_stream(
            io.BytesIO(valid_ct[:hdr_len] + struct.pack(">I", 20) + b"short"), io.BytesIO(), "pw"
        )
    monkeypatch.undo()

    # encrypt_file & decrypt_file collisions:
    src = tmp_path / "plain.txt"
    src.write_bytes(b"abc")
    existing = tmp_path / "exists.out"
    existing.write_bytes(b"occupied")
    with pytest.raises(GofileError) as ce1:
        encrypt_file(src, existing, "pw")
    assert ce1.value.code == "COLLISION"
    with pytest.raises(GofileError) as ce2:
        decrypt_file(src, existing, "pw")
    assert ce2.value.code == "COLLISION"


def test_archive_all_security_and_pack_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GofileError):
        _safe_tar_member_rel("/abs/path")
    with pytest.raises(GofileError):
        _safe_tar_member_rel("a/../b")
    with pytest.raises(GofileError):
        _safe_tar_member_rel("./.")

    # SafeTarExtractor: symlink dir escape, symlink dir target, unsupported type, collision,
    # None extractfile, and header size overflow:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "escape").symlink_to(outside)

    def _make_tar(name: str, setup_fn: Any) -> Path:
        tp = tmp_path / name
        with tarfile.open(tp, "w") as tf:
            setup_fn(tf)
        return tp

    # 1. Symlink directory target rejected on dir member:
    t_symdir = _make_tar(
        "symdir.tar",
        lambda tf: tf.addfile(
            (lambda ti: (setattr(ti, "type", tarfile.DIRTYPE), ti)[1])(tarfile.TarInfo("escape"))
        ),
    )
    with pytest.raises(GofileError):
        SafeTarExtractor.extract_all(t_symdir, dest)

    # 2. Child under symlink directory escapes dest:
    def _add_escape_child(tf: tarfile.TarFile) -> None:
        ti = tarfile.TarInfo("escape/pwn.txt")
        ti.size = 1
        tf.addfile(ti, io.BytesIO(b"x"))

    t_escape = _make_tar("escape_child.tar", _add_escape_child)
    with pytest.raises(GofileError):
        SafeTarExtractor.extract_all(t_escape, dest)

    # 3. Unknown non-file member type (e.g. CONTTYPE / 'X'):
    def _add_weird(tf: tarfile.TarFile) -> None:
        ti = tarfile.TarInfo("weird")
        ti.type = b"9"
        tf.addfile(ti)

    t_weird = _make_tar("weird.tar", _add_weird)
    with pytest.raises(GofileError):
        SafeTarExtractor.extract_all(t_weird, tmp_path / "d_weird")

    # 4. Existing target collision without overwrite:
    d_col = tmp_path / "d_col"
    d_col.mkdir()
    (d_col / "a.txt").write_bytes(b"1")

    def _add_a(tf: tarfile.TarFile) -> None:
        ti = tarfile.TarInfo("a.txt")
        ti.size = 1
        tf.addfile(ti, io.BytesIO(b"2"))

    t_ok = _make_tar("ok.tar", _add_a)
    with pytest.raises(GofileError) as col_err:
        SafeTarExtractor.extract_all(t_ok, d_col, overwrite=False)
    assert col_err.value.code == "COLLISION"

    # 5. extractfile returning None + reader exceeding member.size:
    orig_extractfile = tarfile.TarFile.extractfile
    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, m: None)
    with pytest.raises(GofileError):
        SafeTarExtractor.extract_all(t_ok, tmp_path / "d_none")
    monkeypatch.setattr(
        tarfile.TarFile, "extractfile", lambda self, m: io.BytesIO(b"too-many-bytes")
    )
    with pytest.raises(GofileError):
        SafeTarExtractor.extract_all(t_ok, tmp_path / "d_overflow")
    monkeypatch.setattr(tarfile.TarFile, "extractfile", orig_extractfile)

    # Non-directory source rejected:
    not_dir = tmp_path / "f.txt"
    not_dir.write_bytes(b"1")
    with pytest.raises(GofileError):
        build_deterministic_targz(not_dir, tmp_path / "x.tar.gz")
    with pytest.raises(GofileError):
        archive_upload(SimpleNamespace(), not_dir)

    # archive_upload with explicit .tar.gz name + chunk_size pack mode:
    src_dir = tmp_path / "bundle_src"
    (src_dir / "empty_sub").mkdir(parents=True)
    (src_dir / "doc.txt").write_bytes(b"hello archive")
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.pack_upload",
        lambda client, path, **kw: {"ok": True, "pack_folder_id": "pf1"},
    )
    au = archive_upload(
        SimpleNamespace(),
        src_dir,
        archive_name="custom.tar.gz",
        passphrase="pw",
        chunk_size=1024 * 1024,
    )
    assert au["mode"] == "pack"
    assert au["encrypted"] is True

    # archive_download branches: failed download, multi-file schema error, pack reassembly,
    # missing pack part, encrypted without passphrase:
    class BadDlClient:
        def download(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
            return [{"ok": False}]

    with pytest.raises(GofileError):
        archive_download(BadDlClient(), "code1", tmp_path / "ad1")

    class EmptyDlClient:
        def download(self, *_: Any, **__: Any) -> list[dict[str, Any]]:
            return []

    with pytest.raises(GofileError) as sc_err:
        archive_download(EmptyDlClient(), "code1", tmp_path / "ad2")
    assert sc_err.value.code == "SCHEMA_ERROR"

    # Build a real encrypted tar.gz to test missing passphrase + pack reassembly:
    plain_tgz = tmp_path / "sample.tar.gz"
    build_deterministic_targz(src_dir, plain_tgz)
    enc_tgz = tmp_path / "sample.tar.gz.gftenc"
    encrypt_file(plain_tgz, enc_tgz, "pw")
    enc_bytes = enc_tgz.read_bytes()

    class EncDlClient:
        def download(self, _code: str, staging: Path, **_: Any) -> list[dict[str, Any]]:
            (staging / "sample.tar.gz.gftenc").write_bytes(enc_bytes)
            return [{"ok": True}]

    with pytest.raises(GofileError) as auth_err:
        archive_download(EncDlClient(), "code1", tmp_path / "ad3", passphrase=None)
    assert auth_err.value.code == "AUTH_REQUIRED"

    # Pack-mode archive_download (missing part + valid reassembly):
    class PackArchiveDlClient:
        def __init__(self, include_part: bool) -> None:
            self.include_part = include_part

        def download(self, _code: str, staging: Path, **_: Any) -> list[dict[str, Any]]:
            manifest = {
                "original_name": "sample.tar.gz.gftenc",
                "parts": [{"name": "sample.part.000000"}],
            }
            (staging / f"sample{MANIFEST_SUFFIX}").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            if self.include_part:
                (staging / "sample.part.000000").write_bytes(enc_bytes)
            return [{"ok": True}]

    with pytest.raises(GofileError):
        archive_download(PackArchiveDlClient(False), "c", tmp_path / "ad4", passphrase="pw")
    ad_ok = archive_download(PackArchiveDlClient(True), "c", tmp_path / "ad5", passphrase="pw")
    assert ad_ok["decrypted"] is True
    assert "doc.txt" in ad_ok["files"]


def test_segmented_download_worker_all_fallback_and_error_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dw_mod, "MIN_SEGMENT_SIZE", 4)
    monkeypatch.setattr(
        dw_mod, "_follow_redirects", lambda self, s, url, headers, end: s.get(headers)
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
            limiter=SimpleNamespace(consume=lambda *a, **k: None),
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
                _make_client(lambda h: _CtxResp(200, chunks=[b"", b"1234567890"])),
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
                _make_client(lambda h: _CtxResp(200, chunks=[b"x" * 12])),
                st_over,
                "u",
                10,
                2,
                time.monotonic() + 30,
            )

    with SafeStore(tmp_path, {"name": "s200_short.bin"}) as st_short:
        with pytest.raises(GofileError):
            _transfer_segmented(
                _make_client(lambda h: _CtxResp(200, chunks=[b"123"])),
                st_short,
                "u",
                10,
                2,
                time.monotonic() + 30,
            )

    # 3. Retry on 429 + RequestException then succeed on 206, plus 403 denied, range mismatch,
    # segment overflow, segment truncated, and multi-worker sibling error skip:
    state = {"n": 0}

    def retry_then_206(hdrs: dict[str, str]) -> _CtxResp:
        state["n"] += 1
        if state["n"] == 1:
            return _CtxResp(429, headers={"Retry-After": "0"})
        if state["n"] == 2:
            raise requests.RequestException("net blip")
        rng = hdrs["Range"].split("=")[1]
        lo, hi = (int(x) for x in rng.split("-"))
        return _CtxResp(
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
        lambda h: _CtxResp(403),
        lambda h: _CtxResp(206, headers={"Content-Range": "bytes 0-1/10"}, chunks=[b"ab"]),
        lambda h: _CtxResp(206, headers={"Content-Range": "bytes 0-4/10"}, chunks=[b"abcdef"]),
        lambda h: _CtxResp(206, headers={"Content-Range": "bytes 0-4/10"}, chunks=[b"ab"]),
    ):
        with SafeStore(tmp_path, {"name": f"bad_{id(bad_fn)}.bin"}) as stb:
            with pytest.raises(GofileError):
                _transfer_segmented(_make_client(bad_fn), stb, "u", 10, 2, time.monotonic() + 30)

    # Worker sibling error + skip when segments=4 (ranges 1 & 2 synchronize via barrier, range 3 skips):
    import contextlib as _ctxlib
    import threading as _wth

    w_barrier = _wth.Barrier(2)

    def fail_worker_ranges(hdrs: dict[str, str]) -> _CtxResp:
        rng = hdrs["Range"].split("=")[1]
        lo, hi = (int(x) for x in rng.split("-"))
        if lo == 0:
            return _CtxResp(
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

    # transfer_one post-segmented bad MD5 & destination race collision & fallback False:
    c_full = Gofile(token="tok", auth_mode="api")
    monkeypatch.setattr(dw_mod, "trusted_download_url", lambda link: link)

    def _write_bad_part(
        self: Any, store: SafeStore, url: str, size: int, segs: int, end: float
    ) -> bool:
        with store.open(".part", "wb") as f:
            f.write(b"0123456789")
        return True

    monkeypatch.setattr(dw_mod, "_transfer_segmented", _write_bad_part)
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

    monkeypatch.setattr(dw_mod, "_transfer_segmented", seg_with_race)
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


def test_pack_stream_sync_upload_tree_and_extended_cli_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # --- pack.py branches ---
    f_slice = tmp_path / "slice.bin"
    f_slice.write_bytes(b"abcdef")
    dummy_client = SimpleNamespace(
        remaining=lambda end: 30.0,
        limiter=SimpleNamespace(consume=lambda *a, **k: None),
        cancel_event=None,
        upload_region="fastest",
    )
    monkeypatch.setattr(
        pack_mod,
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

        def post(self, url: str, data: Any, **_: Any) -> _CtxResp:
            if hasattr(data, "read"):
                while data.read(65536):
                    pass
            if self.mode == "net":
                raise requests.RequestException("boom")
            if self.mode == "size":
                return _CtxResp(
                    200,
                    payload={"status": "ok", "data": {"id": "p1", "size": 999, "md5": "0" * 32}},
                )
            return _CtxResp(
                200, payload={"status": "ok", "data": {"id": "p1", "size": 6, "md5": "f" * 32}}
            )

    for m in ("net", "size", "md5"):
        ec = SimpleNamespace(
            token="tok",
            upload_region="auto",
            remaining=lambda end: 30.0,
            limiter=SimpleNamespace(consume=lambda *a, **k: None),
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
    monkeypatch.setattr(pack_mod, "MIN_CHUNK_BYTES", 2)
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

            def post(self, url: str, data: Any, **_: Any) -> _CtxResp:
                for _ in data:
                    pass
                if resp_mode == "net":
                    raise requests.RequestException("err")
                if resp_mode == "size":
                    return _CtxResp(
                        200, payload={"status": "ok", "data": {"id": "f1", "size": 999}}
                    )
                if resp_mode == "md5":
                    return _CtxResp(
                        200,
                        payload={"status": "ok", "data": {"id": "f1", "size": 3, "md5": "0" * 32}},
                    )
                return _CtxResp(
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
            limiter=SimpleNamespace(consume=lambda *a, **k: None),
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

    def _make_sd_client(files: list[dict[str, Any]], resp: _CtxResp) -> Any:
        class _SdSess:
            def __enter__(self) -> _SdSess:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def get(self) -> _CtxResp:
                return resp

        c_obj: Any = SimpleNamespace(
            token=None,
            deadline=30.0,
            cancel_event=None,
            limiter=SimpleNamespace(consume=lambda *a, **k: None),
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
            _make_sd_client([f_item], _CtxResp(200)), "c", io.BytesIO(), file_name="other.bin"
        )
    with pytest.raises(GofileError):
        stream_download(
            _make_sd_client([f_item, {"id": "2", "name": "two.bin"}], _CtxResp(200)),
            "c",
            io.BytesIO(),
        )
    for bad_r in (
        _CtxResp(429),
        _CtxResp(403),
        _CtxResp(200, chunks=[b"", b"abcd"]),
        _CtxResp(200, chunks=[b"ab"]),
        _CtxResp(200, chunks=[b"xyz"]),
    ):
        with pytest.raises(GofileError):
            stream_download(_make_sd_client([f_item], bad_r), "c", io.BytesIO())

    # --- sync.py branches ---
    monkeypatch.setattr(sync_mod, "MAX_SYNC_PAGES", 1)
    sync_src = tmp_path / "sync_src"
    (sync_src / "newsub").mkdir(parents=True)
    (sync_src / "same.txt").write_bytes(b"same")
    (sync_src / "changed.txt").write_bytes(b"new-bytes")
    (sync_src / "newsub" / "added.txt").write_bytes(b"added")
    same_md5 = hashlib.md5(b"same", usedforsecurity=False).hexdigest()

    class SyncFakeClient:
        deadline = 30.0

        def __init__(self, fail_upload: bool = False) -> None:
            self.fail_upload = fail_upload
            self.deleted: list[str] = []

        def require_owner(self) -> None:
            return None

        def remaining(self, end: float) -> float:
            return 30.0

        def info(self, folder_id: str, *, page: int = 1, **_: Any) -> dict[str, Any]:
            if folder_id == "notfolder":
                return {"data": {"type": "file"}}
            if folder_id == "suborphan":
                return {
                    "data": {"type": "folder", "children": {}},
                    "metadata": {"hasNextPage": False},
                }
            return {
                "data": {
                    "type": "folder",
                    "children": {
                        "c_cycle": {"id": folder_id, "type": "folder", "name": "cyc"},
                        "c_bad": {"id": None, "type": "file", "name": "bad"},
                        "c_same1": {
                            "id": "s1",
                            "type": "file",
                            "name": "same.txt",
                            "size": 4,
                            "md5": same_md5,
                        },
                        "c_same2": {
                            "id": "s2",
                            "type": "file",
                            "name": "same.txt",
                            "size": 4,
                            "md5": same_md5,
                        },
                        "c_chg": {
                            "id": "ch1",
                            "type": "file",
                            "name": "changed.txt",
                            "size": 1,
                            "md5": "0" * 32,
                        },
                        "c_orph": {
                            "id": "or1",
                            "type": "file",
                            "name": "orphan.txt",
                            "size": 2,
                            "md5": "1" * 32,
                        },
                        "c_odir": {"id": "suborphan", "type": "folder", "name": "olddir"},
                        "c_note": {"id": "nt1", "type": "note", "name": "n"},
                    },
                },
                "metadata": {"hasNextPage": True},
            }

        def request(self, *_: Any, **__: Any) -> dict[str, Any]:
            return {"data": {"id": "newsubid"}}

        def upload(self, path: Path, **_: Any) -> dict[str, Any]:
            if self.fail_upload:
                time.sleep(0.01)
                raise GofileError("NETWORK_ERROR", "upload boom")
            return {"file_id": "up1"}

        def delete(self, ids: list[str]) -> dict[str, Any]:
            self.deleted.extend(ids)
            return {"deleted": ids}

    sfc = SyncFakeClient()
    with pytest.raises(GofileError):
        sync_push(sfc, sync_src, "rootfld", workers=0)
    with pytest.raises(GofileError):
        sync_push(sfc, tmp_path / "missing_dir", "rootfld")
    with pytest.raises(GofileError):
        sync_push(sfc, sync_src, "notfolder")

    dry_m = sync_push(sfc, sync_src, "rootfld", workers=2, dry_run=True, mirror=True)
    assert dry_m["planned_remote_deletes"] >= 4
    live_m = sync_push(sfc, sync_src, "rootfld", workers=2, dry_run=False, mirror=True)
    assert live_m["deleted_remote"] >= 4
    with pytest.raises(GofileError):
        sync_push(SyncFakeClient(fail_upload=True), sync_src, "rootfld", workers=1)

    # sync_pull: invalid workers, dry_run, collision, partial failure:
    pull_dir = tmp_path / "pull_dir"
    pull_dir.mkdir()
    (pull_dir / "same.txt").write_bytes(b"same")
    remote_walk = [
        {"id": "1", "name": "same.txt", "size": 4, "md5": same_md5, "_parts": []},
        {"id": "2", "name": "new.txt", "size": 3, "md5": "abc", "_parts": []},
    ]
    pull_client = SimpleNamespace(
        deadline=30.0,
        walk=lambda code, password=None, _end=None: list(remote_walk),
        _get_one=lambda f, out_root, verify, segments=1, _end=None: {"ok": False},
    )
    with pytest.raises(GofileError):
        sync_pull(pull_client, "code", pull_dir, workers=0)
    dp = sync_pull(pull_client, "code", pull_dir, dry_run=True)
    assert dp["skipped"] == 1 and dp["to_download"] == 1
    with pytest.raises(GofileError) as pf_err:
        sync_pull(pull_client, "code", pull_dir, dry_run=False)
    assert pf_err.value.code == "PARTIAL_FAILURE"

    (pull_dir / "new.txt").write_bytes(b"different-size-or-content")
    with pytest.raises(GofileError) as col_p:
        sync_pull(pull_client, "code", pull_dir, dry_run=False)
    assert col_p.value.code == "COLLISION"
    monkeypatch.undo()

    # --- upload_tree.py branches ---
    ut_src = tmp_path / "ut_src"
    (ut_src / "sub").mkdir(parents=True)
    (ut_src / "a.txt").write_bytes(b"aaa")
    (ut_src / "sub" / "b.txt").write_bytes(b"bbb")
    c_ut = Gofile(token="tok", auth_mode="api")
    with pytest.raises(GofileError):
        c_ut.upload_tree(ut_src, "dest", tmp_path / "j_badw", workers=0)

    # First upload a.txt cleanly, fail b.txt with unverified remote, then resume+reconcile:
    calls_ut = {"b": 0}
    monkeypatch.setattr(
        c_ut,
        "request",
        lambda method, path, **kw: {"data": {"id": "subid"}},
    )

    def fake_ut_upload(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        md5 = hashlib.md5(p.read_bytes(), usedforsecurity=False).hexdigest()
        if p.name == "b.txt" and calls_ut["b"] == 0:
            calls_ut["b"] += 1
            return {"file_id": "bfid", "sha256": sha, "md5": md5, "verified_remote": False}
        return {
            "file_id": f"id-{p.name.replace('.', '-')}",
            "sha256": sha,
            "md5": md5,
            "verified_remote": True,
        }

    monkeypatch.setattr(c_ut, "upload", fake_ut_upload)
    a_md5 = hashlib.md5(b"aaa", usedforsecurity=False).hexdigest()

    def fake_ut_info(code: str, **kw: Any) -> dict[str, Any]:
        if code == "id-a-txt":
            return {
                "data": {"id": "id-a-txt", "type": "file", "name": "a.txt", "size": 3, "md5": a_md5}
            }
        if code == "subid":
            return {
                "data": {"id": "subid", "type": "folder", "children": {}},
                "metadata": {"hasNextPage": False},
            }
        return {
            "data": {
                "type": "folder",
                "children": {
                    "x": {
                        "id": "id-a-txt",
                        "type": "file",
                        "name": "a.txt",
                        "size": 3,
                        "md5": a_md5,
                    },
                    "y": {"id": "subid", "type": "folder", "name": "sub"},
                },
            },
            "metadata": {"hasNextPage": False},
        }

    monkeypatch.setattr(c_ut, "info", fake_ut_info)
    job_ut = tmp_path / "job_ut"
    partial = c_ut.upload_tree(ut_src, "destfld", job_ut, workers=1, journal_backend="sqlite")
    assert partial["failed"] == 1
    assert partial["error"]["code"] == "INTEGRITY_ERROR"

    resumed = c_ut.upload_tree(
        ut_src, "destfld", job_ut, resume=True, reconcile=True, workers=2, journal_backend="sqlite"
    )
    assert resumed["completed"] == 2

    # --- cli/extended_commands.py full CLI dispatch coverage ---
    tok_f = tmp_path / "cli.token"
    tok_f.write_text("tok1\n", encoding="utf-8")
    os.chmod(tok_f, 0o600)
    pool_f = tmp_path / "cli.tokens"
    pool_f.write_text("tok1\ntok2\n", encoding="utf-8")
    os.chmod(pool_f, 0o600)

    # Crypto CLI errors & success:
    plain_in = tmp_path / "in.bin"
    plain_in.write_bytes(b"secret-data")
    assert engine.main(["encrypt", str(plain_in), "--json"]) == 2
    assert engine.main(["encrypt", str(plain_in), "-o", str(tmp_path / "o.enc"), "--json"]) == 2
    monkeypatch.setenv("GFT_TEST_KEY", "passphrase123")
    enc_out = tmp_path / "out.gftenc"
    dec_out = tmp_path / "out.plain"
    assert (
        engine.main(
            ["encrypt", str(plain_in), "-o", str(enc_out), "--key-env", "GFT_TEST_KEY", "--json"]
        )
        == 0
    )
    assert (
        engine.main(
            ["decrypt", str(enc_out), "-o", str(dec_out), "--key-env", "GFT_TEST_KEY", "--json"]
        )
        == 0
    )
    assert dec_out.read_bytes() == b"secret-data"

    # Sync CLI validation errors & dispatches:
    assert engine.main(["sync", str(sync_src), "--bidirectional", "--pull", "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--bidirectional", "--json"]) == 2
    assert engine.main(["sync", "code1", "--pull", "--mirror", "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--json"]) == 2
    assert engine.main(["sync", str(sync_src), "--folder-id", "f1", "--mirror", "--json"]) == 2

    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_bidirectional",
        lambda *a, **k: {"direction": "bidirectional"},
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_pull", lambda *a, **k: {"direction": "pull"}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.sync.sync_push", lambda *a, **k: {"direction": "push"}
    )
    assert (
        engine.main(
            [
                "sync",
                str(sync_src),
                "--bidirectional",
                "--folder-id",
                "f1",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )
    assert engine.main(["sync", "code1", "--pull", "-o", str(tmp_path), "--json"]) == 0
    assert (
        engine.main(
            [
                "sync",
                str(sync_src),
                "--folder-id",
                "f1",
                "--mirror",
                "--yes",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )

    # Quota CLI single + pool:
    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda c: {"account_id": "a1"})
    monkeypatch.setattr(
        "gofile_tool.api.quota.compute_pool_quota",
        lambda factory, toks: {"pool_size": len(toks), "probe": type(factory(toks[0])).__name__},
    )
    assert engine.main(["quota", "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["quota", "--token-pool", str(pool_f), "--json"]) == 0

    # job-reconcile CLI:
    assert engine.main(["job-reconcile", "--token-file", str(tok_f), "--json"]) == 2
    monkeypatch.setattr(
        "gofile_tool.jobs.reconcile.reconcile_upload_job",
        lambda c, jd, apply=False: {"reconciled": True},
    )
    assert (
        engine.main(
            ["job-reconcile", "--job-dir", str(tmp_path), "--token-file", str(tok_f), "--json"]
        )
        == 0
    )

    # pack-upload, pack-download, archive-upload, archive-download, stream-upload, stream-download, batch --segments, dedup, clone:
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_upload", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.transfers.pack.pack_download", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.archive_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_upload", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        "gofile_tool.transfers.stream_io.stream_download", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr("gofile_tool.api.dedup.dedup_folder", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("gofile_tool.api.dedup.clone_content", lambda *a, **k: {"ok": True})

    assert engine.main(["pack-upload", str(plain_in), "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["pack-download", "code1", "-o", str(tmp_path), "--json"]) == 0
    # archive-upload guest missing export-token + unset --key-env + valid:
    assert engine.main(["archive-upload", str(sync_src), "--json"]) == 2
    assert (
        engine.main(
            [
                "archive-upload",
                str(sync_src),
                "--token-file",
                str(tok_f),
                "--key-env",
                "UNSET_ENV_X",
                "--json",
            ]
        )
        == 2
    )
    assert (
        engine.main(
            [
                "archive-upload",
                str(sync_src),
                "--token-file",
                str(tok_f),
                "--key-env",
                "GFT_TEST_KEY",
                "--json",
            ]
        )
        == 0
    )
    assert engine.main(["archive-download", "code1", "-o", str(tmp_path), "--json"]) == 0

    # stream-upload missing --name, guest missing --export-token, file target, and stdin target:
    assert engine.main(["stream-upload", "--token-file", str(tok_f), "--json"]) == 2
    assert engine.main(["stream-upload", "--name", "a.bin", "--json"]) == 2
    assert (
        engine.main(
            [
                "stream-upload",
                str(plain_in),
                "--name",
                "a.bin",
                "--token-file",
                str(tok_f),
                "--json",
            ]
        )
        == 0
    )
    assert (
        engine.main(["stream-upload", "-", "--name", "a.bin", "--token-file", str(tok_f), "--json"])
        == 0
    )

    # stream-download to explicit output file:
    sd_file = tmp_path / "sd_out.bin"
    assert engine.main(["stream-download", "code1", "-o", str(sd_file), "--json"]) == 0

    # batch with --segments 2:
    batch_list = tmp_path / "targets.txt"
    batch_list.write_text("code1\n", encoding="utf-8")
    monkeypatch.setattr(
        engine,
        "Gofile",
        lambda **kw: SimpleNamespace(
            token="tok",
            warnings=[],
            download=lambda *a, **k: [{"file": "x", "ok": True}],
        ),
    )
    assert (
        engine.main(
            ["batch", str(batch_list), "-o", str(tmp_path / "bout"), "--segments", "2", "--json"]
        )
        == 0
    )

    # dedup & clone CLI:
    assert engine.main(["dedup", "fld1", "--token-file", str(tok_f), "--json"]) == 0
    assert engine.main(["clone", "code1", "--token-file", str(tok_f), "--json"]) == 2
    assert (
        engine.main(
            ["clone", "code1", "--destination", "fld1", "--token-file", str(tok_f), "--json"]
        )
        == 0
    )
    capsys.readouterr()
