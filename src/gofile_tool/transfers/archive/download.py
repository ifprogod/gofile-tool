"""Archive download and single-member extraction over HTTP ranges."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import (
    component,
)
from gofile_tool.filesystem.source import open_source
from gofile_tool.transfers.crypto import ENCRYPTED_SUFFIX, decrypt_file
from gofile_tool.transfers.pack import MANIFEST_SUFFIX

from .common import INDEX_SUFFIX
from .extract import SafeTarExtractor


def archive_download(
    client: Any,
    code: str,
    outdir: Union[str, os.PathLike[str]] = ".",
    *,
    passphrase: Optional[str] = None,
    private_key: Optional[str] = None,
    password: Optional[str] = None,
    workers: int = 4,
    segments: int = 1,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Download a remote `.tar.{gz,zst,xz}` / `.gftenc` (or `.gftpack`), decrypt, and safely extract."""
    dest_root = Path(outdir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="gft-archive-dl-", dir=str(dest_root)) as staging_str:
        staging = Path(staging_str)
        os.chmod(staging, 0o700)
        dl = client.download(
            code, staging, workers=workers, segments=segments, verify=True, password=password
        )
        failed = [r for r in dl if not r.get("ok")]
        if failed:
            raise GofileError("PARTIAL_FAILURE", f"{len(failed)} archive files failed to download")

        manifests = list(staging.rglob(f"*{MANIFEST_SUFFIX}"))
        if manifests:
            unpack_dir = staging / "_reassembled"
            unpack_dir.mkdir()
            manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
            orig_name = component(manifest["original_name"])
            bundle_path = unpack_dir / orig_name
            with open(bundle_path, "wb") as out_fh:
                for part in manifest["parts"]:
                    pname = component(part["name"])
                    matches = list(staging.rglob(pname))
                    if len(matches) != 1:
                        raise GofileError("INTEGRITY_ERROR", f"Missing archive pack part: {pname}")
                    with open_source(matches[0]) as pfh:
                        for buf in iter(lambda: pfh.read(1 << 20), b""):
                            out_fh.write(buf)
        else:
            files = [
                p for p in staging.rglob("*") if p.is_file() and not p.name.endswith(INDEX_SUFFIX)
            ]
            if len(files) != 1:
                raise GofileError(
                    "SCHEMA_ERROR",
                    f"Expected a single remote archive file, found {len(files)} files",
                )
            bundle_path = files[0]

        decrypted = False
        if bundle_path.name.endswith(ENCRYPTED_SUFFIX):
            if not passphrase and not private_key:
                raise GofileError(
                    "AUTH_REQUIRED",
                    "Archive is GFTENC-encrypted; supply --key-env or --identity-key-env to decrypt before extraction",
                )
            plain_tar = staging / bundle_path.name[: -len(ENCRYPTED_SUFFIX)]
            if private_key is None and passphrase is not None:
                decrypt_file(bundle_path, plain_tar, passphrase)
            else:
                decrypt_file(bundle_path, plain_tar, passphrase, private_key=private_key)
            bundle_path = plain_tar
            decrypted = True

        extracted = SafeTarExtractor.extract_all(bundle_path, dest_root, overwrite=overwrite)

    return {
        "ok": True,
        "outdir": str(dest_root),
        "extracted_count": len(extracted),
        "files": extracted,
        "decrypted": decrypted,
    }
