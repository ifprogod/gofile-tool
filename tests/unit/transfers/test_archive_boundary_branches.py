"""Archive boundaries: invalid sources, safe tar extraction, pack mode, download errors."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.transfers.archive import (
    SafeTarExtractor,
    _safe_tar_member_rel,
    archive_download,
    archive_upload,
    build_deterministic_targz,
)
from gofile_tool.transfers.crypto import (
    encrypt_file,
)
from gofile_tool.transfers.pack import (
    MANIFEST_SUFFIX,
)


def test_archive_rejects_invalid_sources_and_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(GofileError):
        _safe_tar_member_rel("/abs/path")
    with pytest.raises(GofileError):
        _safe_tar_member_rel("a/../b")
    with pytest.raises(GofileError):
        _safe_tar_member_rel("./.")

    # Non-directory source rejected:
    not_dir = tmp_path / "f.txt"
    not_dir.write_bytes(b"1")
    with pytest.raises(GofileError):
        build_deterministic_targz(not_dir, tmp_path / "x.tar.gz")
    with pytest.raises(GofileError):
        archive_upload(SimpleNamespace(), not_dir)


def test_safe_tar_extractor_security_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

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


def test_archive_upload_pack_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    # archive_upload with explicit .tar.gz name + chunk_size pack mode:
    src_dir = tmp_path / "bundle_src"
    (src_dir / "empty_sub").mkdir(parents=True)
    (src_dir / "doc.txt").write_bytes(b"hello archive")
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.upload.pack_upload",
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


def test_archive_download_error_and_pack_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # archive_upload with explicit .tar.gz name + chunk_size pack mode:
    src_dir = tmp_path / "bundle_src"
    (src_dir / "empty_sub").mkdir(parents=True)
    (src_dir / "doc.txt").write_bytes(b"hello archive")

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
