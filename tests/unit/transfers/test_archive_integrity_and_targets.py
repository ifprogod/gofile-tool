"""Archive extraction: folder target reporting and integrity errors for non-tar input."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli.command_help import (
    command_help_text,
)
from gofile_tool.errors import GofileError
from gofile_tool.transfers.archive import SafeTarExtractor, archive_download, archive_extract_member

CONTENT_ID = "11111111-2222-3333-4444-555555555555"


def _assert_integrity_error(path: Path, dest: Path) -> None:
    with pytest.raises(GofileError) as err:
        SafeTarExtractor.extract_all(path, dest)
    assert err.value.code == "INTEGRITY_ERROR"
    assert err.value.exit_code == 5
    assert "not a valid or complete tar file" in str(err.value)


def test_archive_extract_documents_and_reports_the_folder_target(tmp_path: Path) -> None:
    help_text = command_help_text("archive-extract")
    assert "FOLDER_ID" in help_text
    assert "CONTENT_ID" not in help_text
    assert "gft archive-extract FOLDER_ID --member src/main.py" in help_text

    class _NoIndex:
        token = "tok"
        deadline = 30.0

        def walk(self, code: str, *, password: Any, _end: float) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "payload.tar", "size": 3}]

    with pytest.raises(GofileError) as missing:
        archive_extract_member(_NoIndex(), CONTENT_ID, "src/main.py", tmp_path / "out")
    assert missing.value.code == "NOT_FOUND"
    assert "folder id" in str(missing.value)


def test_non_tar_and_truncated_archives_are_integrity_errors(tmp_path: Path) -> None:
    plain = tmp_path / "payload.bin"
    plain.write_bytes(b"this is definitely not a tar archive\n" * 64)
    _assert_integrity_error(plain, tmp_path / "out-plain")

    fake_gz = tmp_path / "broken.tar.gz"
    fake_gz.write_bytes(b"not gzip at all")
    _assert_integrity_error(fake_gz, tmp_path / "out-gz")

    fake_xz = tmp_path / "broken.tar.xz"
    fake_xz.write_bytes(b"not xz at all")
    _assert_integrity_error(fake_xz, tmp_path / "out-xz")

    fake_zst = tmp_path / "broken.tar.zst"
    fake_zst.write_bytes(b"not zstd at all")
    _assert_integrity_error(fake_zst, tmp_path / "out-zst")

    cut = tmp_path / "cut.tar"
    payload = b"x" * 4096
    with tarfile.open(cut, "w") as tf:
        info = tarfile.TarInfo("f.bin")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    cut.write_bytes(cut.read_bytes()[:1024])
    _assert_integrity_error(cut, tmp_path / "out-cut")

    # A complete archive still extracts normally.
    good = tmp_path / "good.tar"
    with tarfile.open(good, "w") as tf:
        info = tarfile.TarInfo("f.bin")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    assert SafeTarExtractor.extract_all(good, tmp_path / "out-good") == ["f.bin"]
    assert (tmp_path / "out-good" / "f.bin").read_bytes() == payload


def test_archive_download_of_a_non_tar_target_reports_integrity_error(tmp_path: Path) -> None:
    class _NonTarClient:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            path = Path(outdir) / "payload.bin"
            path.write_bytes(b"remote payload that is not a tar archive\n" * 32)
            return [{"file": "payload.bin", "path": str(path), "ok": True}]

    outdir = tmp_path / "extracted"
    with pytest.raises(GofileError) as err:
        archive_download(_NonTarClient(), CONTENT_ID, outdir)
    assert err.value.code == "INTEGRITY_ERROR"
    assert "payload.bin" in str(err.value)
    assert list(outdir.iterdir()) == []
