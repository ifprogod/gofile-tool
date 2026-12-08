"""Archive upload/download with encryption and the safe tar extractor."""

import io
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile, GofileError


def test_archive_upload_download_encrypted_and_safe_tar_extractor(tmp_path: Path) -> None:
    import tarfile

    from gofile_tool.transfers.archive import SafeTarExtractor

    src_dir = tmp_path / "project"
    (src_dir / "sub").mkdir(parents=True)
    (src_dir / "README.md").write_text("hello archive", encoding="utf-8")
    (src_dir / "sub" / "data.bin").write_bytes(b"\x00\x01\x02\x03" * 256)

    stored: dict[str, tuple[str, bytes]] = {}
    client = Gofile(token="owner-tok", auth_mode="api")

    def fake_upload(path: Path, **kw: Any) -> dict[str, Any]:
        p = Path(path)
        raw = p.read_bytes()
        stored["blob"] = (p.name, raw)
        return {
            "ok": True,
            "file_id": "arc1",
            "name": p.name,
            "size": len(raw),
            "code": "ARCCODE",
            "link": "https://gofile.io/d/ARCCODE",
        }

    def fake_download(code: str, outdir: Path, **kw: Any) -> list[dict[str, Any]]:
        fname, raw = stored["blob"]
        dst = Path(outdir) / fname
        dst.write_bytes(raw)
        return [{"ok": True, "file": fname, "path": str(dst)}]

    client.upload = fake_upload  # type: ignore[method-assign]
    client.download = fake_download  # type: ignore[method-assign]

    up = client.archive_upload(src_dir, passphrase="strong-archive-secret")
    assert up["ok"] is True and up["encrypted"] is True and up["file_count"] == 2
    assert stored["blob"][0].endswith(".tar.gz.gftenc")

    # Missing passphrase fails closed
    out_dir = tmp_path / "extracted"
    with pytest.raises(GofileError, match="encrypted"):
        client.archive_download("ARCCODE", out_dir)

    dl = client.archive_download("ARCCODE", out_dir, passphrase="strong-archive-secret")
    assert dl["ok"] is True and dl["decrypted"] is True and dl["extracted_count"] == 2
    assert (out_dir / "README.md").read_text(encoding="utf-8") == "hello archive"
    assert (out_dir / "sub" / "data.bin").read_bytes() == b"\x00\x01\x02\x03" * 256

    # SafeTarExtractor blocks path traversal & symlinks
    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="../escape.txt")
        ti.size = 4
        tf.addfile(ti, io.BytesIO(b"nope"))
    with pytest.raises(GofileError, match="traversal"):
        SafeTarExtractor.extract_all(evil_tar, tmp_path / "safe_dest")

    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="bad_link")
        ti.type = tarfile.SYMTYPE
        ti.linkname = "/etc/passwd"
        tf.addfile(ti)
    with pytest.raises(GofileError, match="rejected"):
        SafeTarExtractor.extract_all(sym_tar, tmp_path / "safe_dest2")
    client.close()
