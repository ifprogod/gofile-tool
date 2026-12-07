"""Regression and hardening tests for the 0.3.1 remediation wave."""

from __future__ import annotations

import io
import json
import os
import stat
import tarfile
from argparse import Namespace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from gofile_tool.cli import v030_handlers
from gofile_tool.errors import GofileError
from gofile_tool.transfers import archive, crypto
from tests.unit.transfers.test_transfer_engines import FakeResp, InMemoryGofileRepoClient

POSIX = os.name == "posix"


def test_keygen_force_repairs_existing_private_key_mode(tmp_path: Path) -> None:
    key_path = tmp_path / "identity.json"
    key_path.write_text("stale", encoding="utf-8")
    os.chmod(key_path, 0o644)
    result = v030_handlers.run_keygen_command(
        Namespace(out=str(key_path), passphrase_env=None, force=True, key_type="x25519")
    )
    assert result["ok"] is True
    payload = json.loads(key_path.read_text(encoding="utf-8"))
    assert payload["algorithm"] == "x25519"
    assert len(payload["private_key"]) == 64
    if POSIX:
        assert stat.S_IMODE(key_path.stat().st_mode) == 0o600


@pytest.mark.skipif(not POSIX, reason="POSIX symlink semantics")
def test_keygen_refuses_symlink_destination(tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    target.write_text("do not replace", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(GofileError, match="symbolic link"):
        v030_handlers.run_keygen_command(
            Namespace(out=str(link), passphrase_env=None, force=True, key_type="x25519")
        )
    assert target.read_text(encoding="utf-8") == "do not replace"


def test_argon2id_missing_backend_has_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = crypto.importlib.import_module

    def fake_import(name: str, package: str | None = None) -> Any:
        if name.endswith(".argon2"):
            raise ImportError("old cryptography")
        return real_import(name, package)

    monkeypatch.setattr(crypto.importlib, "import_module", fake_import)
    with pytest.raises(GofileError, match=r"cryptography>=44"):
        crypto._derive_argon2id_key("correct horse", b"0" * 16)


def _indexed_zstd_source(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "mod.py").write_bytes(b"VALUE = 42\n" * 100)
    # Larger than one 1 MiB seekable frame, including incompressible-ish bytes.
    (src / "big.bin").write_bytes(bytes(range(256)) * 10_000)
    return src


def test_seekable_zstd_index_roundtrip_and_single_member_range(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    client.folders["zst-idx"] = {
        "id": "zst-idx",
        "name": "zst-idx",
        "type": "folder",
        "children": {},
    }
    uploaded = archive.archive_upload(
        client, src, folder_id="zst-idx", compression="zst", with_index=True
    )
    assert uploaded["compression"] == "zst"
    assert uploaded["indexed_members"] == 2

    names = {str(item["name"]) for item in client.folders["zst-idx"]["children"].values()}
    assert names == {"src.tar.zst", "src.tar.zst.gftidx.json"}
    index_item = next(
        item
        for item in client.folders["zst-idx"]["children"].values()
        if str(item["name"]).endswith(archive.INDEX_SUFFIX)
    )
    index_doc = json.loads(client.http_blobs[str(index_item["link"])].decode("utf-8"))
    assert index_doc["compression"] == "zst"
    assert index_doc["seekable"] is True
    assert len(index_doc["chunks"]) >= 3
    assert index_doc["chunks"][0]["uncompressed_offset"] == 0

    ranges: list[str] = []
    original_get = client.session
    inner = original_get()

    class RecordingSession:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, url: str, headers: dict[str, str] | None = None, **kw: Any) -> Any:
            if headers and "Range" in headers:
                ranges.append(str(headers["Range"]))
            return inner.get(url, headers=headers, **kw)

    client.session = lambda: RecordingSession()  # type: ignore[method-assign]
    try:
        out = tmp_path / "single"
        result = archive.archive_extract_member(client, "zst-idx", "pkg/mod.py", out)
        assert result["verified"] is True
        assert (out / "pkg" / "mod.py").read_bytes() == (src / "pkg" / "mod.py").read_bytes()
        big_out = tmp_path / "big"
        big_result = archive.archive_extract_member(client, "zst-idx", "big.bin", big_out)
        assert big_result["size"] == 2_560_000
        assert (big_out / "big.bin").read_bytes() == (src / "big.bin").read_bytes()
    finally:
        client.session = original_get  # type: ignore[method-assign]
    assert ranges, "seekable extraction must issue Range requests"
    # One small member is covered by one frame, not the whole archive.
    first_lo, first_hi = ranges[0].removeprefix("bytes=").split("-", 1)
    assert int(first_hi) - int(first_lo) < 200_000

    full_out = tmp_path / "full"
    full = archive.archive_download(client, "zst-idx", full_out)
    assert full["extracted_count"] == 2
    assert (full_out / "big.bin").read_bytes() == (src / "big.bin").read_bytes()


def test_zstd_index_rejects_encryption_and_pack(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    with pytest.raises(GofileError, match="without encryption/pack"):
        archive.archive_upload(
            client,
            src,
            folder_id="root1",
            compression="zst",
            with_index=True,
            passphrase="secret",
        )
    with pytest.raises(GofileError, match="without encryption/pack"):
        archive.archive_upload(
            client,
            src,
            folder_id="root1",
            compression="zst",
            with_index=True,
            chunk_size=1024,
        )
    with pytest.raises(GofileError, match="compression='none'` or `compression='zst"):
        archive.archive_upload(client, src, folder_id="root1", compression="gz", with_index=True)


def _make_tar(path: Path, members: list[tuple[tarfile.TarInfo, bytes]]) -> Path:
    with tarfile.open(path, "w") as tf:
        for info, data in members:
            tf.addfile(info, io.BytesIO(data) if info.isfile() else None)
    return path


def test_extraction_limits_and_safe_modes(tmp_path: Path) -> None:
    file_info = tarfile.TarInfo("bin/run.sh")
    file_info.size = 3
    file_info.mode = 0o4755
    data_info = tarfile.TarInfo("data.txt")
    data_info.size = 4
    data_info.mode = 0o666
    tar_path = _make_tar(
        tmp_path / "modes.tar",
        [(file_info, b"abc"), (data_info, b"data")],
    )
    out = tmp_path / "out"
    archive.SafeTarExtractor.extract_all(tar_path, out)
    if POSIX:
        assert stat.S_IMODE((out / "bin/run.sh").stat().st_mode) == 0o700
        assert stat.S_IMODE((out / "data.txt").stat().st_mode) == 0o600
        assert stat.S_IMODE((out / "bin").stat().st_mode) == 0o700

    with pytest.raises(GofileError) as member_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "m", max_members=1)
    assert member_limit.value.code == "LIMIT_EXCEEDED"
    with pytest.raises(GofileError) as file_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "f", max_member_bytes=2)
    assert file_limit.value.code == "LIMIT_EXCEEDED"
    with pytest.raises(GofileError) as total_limit:
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "t", max_total_bytes=5)
    assert total_limit.value.code == "LIMIT_EXCEEDED"


def test_extraction_rejects_duplicate_members(tmp_path: Path) -> None:
    info1 = tarfile.TarInfo("same.txt")
    info1.size = 1
    info2 = tarfile.TarInfo("same.txt")
    info2.size = 1
    tar_path = _make_tar(tmp_path / "dup.tar", [(info1, b"a"), (info2, b"b")])
    with pytest.raises(GofileError, match="Duplicate tar member"):
        archive.SafeTarExtractor.extract_all(tar_path, tmp_path / "dup-out")


def test_extraction_portable_fallback_and_interrupted_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = tarfile.TarInfo("a.txt")
    info.size = 1
    info.mode = 0o755
    tar_path = _make_tar(tmp_path / "one.tar", [(info, b"x")])
    monkeypatch.setattr(archive, "_DIRFD_SUPPORTED", False)
    out = tmp_path / "fallback"
    result = archive.SafeTarExtractor.extract_all(tar_path, out)
    assert result == ["a.txt"]
    assert (out / "a.txt").read_bytes() == b"x"
    if POSIX:
        assert stat.S_IMODE((out / "a.txt").stat().st_mode) == 0o700

    def broken_extract(self: tarfile.TarFile, member: tarfile.TarInfo) -> Any:
        return io.BytesIO(b"too many bytes")

    monkeypatch.setattr(tarfile.TarFile, "extractfile", broken_extract)
    broken_out = tmp_path / "broken"
    with pytest.raises(GofileError, match="exceeded header size"):
        archive.SafeTarExtractor.extract_all(tar_path, broken_out)
    leftovers = [p for p in broken_out.rglob("*") if p.is_file()]
    assert leftovers == []


@pytest.mark.skipif(not POSIX, reason="POSIX symlink semantics")
def test_dirfd_extraction_blocks_symlink_swap_target(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "link").symlink_to(outside, target_is_directory=True)
    info = tarfile.TarInfo("link/pwned.txt")
    info.size = 1
    tar_path = _make_tar(tmp_path / "escape.tar", [(info, b"x")])
    with pytest.raises(GofileError, match="Symlink or non-directory"):
        archive.SafeTarExtractor.extract_all(tar_path, dest)
    assert list(outside.iterdir()) == []


def test_seekable_zstd_truncated_frame_cleans_part(tmp_path: Path) -> None:
    src = _indexed_zstd_source(tmp_path)
    client = InMemoryGofileRepoClient()
    client.folders["zst-trunc"] = {
        "id": "zst-trunc",
        "name": "zst",
        "type": "folder",
        "children": {},
    }
    archive.archive_upload(client, src, folder_id="zst-trunc", compression="zst", with_index=True)
    archive_item = next(
        item
        for item in client.folders["zst-trunc"]["children"].values()
        if str(item["name"]).endswith(".tar.zst")
    )
    url = str(archive_item["link"])
    body = client.http_blobs[url]
    client.get_hook = lambda u, headers, kw: (
        FakeResp(206, body[:11], {}) if u == url and "Range" in headers else None
    )
    out = tmp_path / "truncated"
    with pytest.raises(GofileError, match="Truncated HTTP Range"):
        archive.archive_extract_member(client, "zst-trunc", "big.bin", out)
    assert [p for p in out.rglob("*.part")] == []


@given(st.text(max_size=160))
def test_fuzz_safe_tar_member_rel_never_escapes(name: str) -> None:
    try:
        rel = archive._safe_tar_member_rel(name)
    except GofileError:
        return
    assert not rel.is_absolute()
    assert ".." not in rel.parts
