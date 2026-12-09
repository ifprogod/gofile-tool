"""Archive upload and download without encryption."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool.transfers.archive import (
    archive_download,
    archive_upload,
    build_deterministic_targz,
)


def test_archive_upload_and_download_without_encryption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 6. archive.py: passphrase=None + chunk_size pack mode (178->185) and plain .tar.gz archive_download (261->272):
    arc_src = tmp_path / "arc_src"
    arc_src.mkdir()
    (arc_src / "x.txt").write_bytes(b"plain")
    monkeypatch.setattr(
        "gofile_tool.transfers.archive.upload.pack_upload",
        lambda *a, **k: {"ok": True, "pack_folder_id": "pf"},
    )
    res_au_plain = archive_upload(
        SimpleNamespace(), arc_src, passphrase=None, chunk_size=1024 * 1024
    )
    assert res_au_plain["encrypted"] is False and res_au_plain["mode"] == "pack"
    monkeypatch.undo()

    plain_tar_file = tmp_path / "plain_bundle.tar.gz"
    build_deterministic_targz(arc_src, plain_tar_file)
    plain_tar_bytes = plain_tar_file.read_bytes()
    res_ad_plain = archive_download(
        SimpleNamespace(
            download=lambda _c, st, **kw: (
                (st / "plain_bundle.tar.gz").write_bytes(plain_tar_bytes) and [{"ok": True}]
            )
        ),
        "c",
        tmp_path / "ad_plain_out",
    )
    assert res_ad_plain["decrypted"] is False
