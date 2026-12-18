"""Archive upload of a local tree as one compressed, indexed object."""

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component
from gofile_tool.transfers.crypto import ENCRYPTED_SUFFIX, encrypt_file
from gofile_tool.transfers.pack import _can_stream_directly, _upload_raw_buffer, pack_upload

from .build import (
    _archive_extension,
    _file_digest_and_size,
    _normalize_compression,
    _write_seekable_zstd_from_tar,
    build_deterministic_archive,
    build_tar_index,
)
from .common import INDEX_SUFFIX


def _archive_stem(archive_name: Optional[str], root_name: str, ext: str) -> str:
    """Derive the archive file stem, appending the compression extension when missing."""
    stem = component(archive_name) if archive_name else component(root_name or "archive")
    if not any(stem.endswith(suf) for suf in (".tar.gz", ".tar.zst", ".tar.xz", ".tar")):
        stem = f"{stem}{ext}"
    return stem


def _build_archive(
    tmp: Path,
    root: Path,
    stem: str,
    compression: str,
    with_index: bool,
    selection: dict[str, Any],
) -> tuple[Path, Optional[dict[str, Any]], dict[str, Any]]:
    """Build the tar payload (and optional seekable index) inside `tmp`."""
    tar_path = tmp / stem
    index_doc: Optional[dict[str, Any]] = None
    if with_index and compression == "zst":
        # Build one deterministic uncompressed tar, index its true member
        # offsets, then publish the exact same bytes as independent frames.
        plain_tar = tmp / f".{stem}.gftidx-source.tar"
        plain_stats = build_deterministic_archive(root, plain_tar, compression="none", **selection)
        index_doc = build_tar_index(plain_tar)
        chunks = _write_seekable_zstd_from_tar(plain_tar, tar_path)
        archive_sha, archive_size = _file_digest_and_size(tar_path)
        stats = {
            **plain_stats,
            "compression": "zst",
            "archive_bytes": archive_size,
            "archive_sha256": archive_sha,
        }
        index_doc.update(
            {
                "compression": "zst",
                "seekable": True,
                "frame_size": 1 << 20,
                "chunks": chunks,
            }
        )
        plain_tar.unlink(missing_ok=True)
    else:
        stats = build_deterministic_archive(root, tar_path, compression=compression, **selection)
        if with_index:
            index_doc = build_tar_index(tar_path)
            index_doc.update({"compression": "none", "seekable": True})
    return tar_path, index_doc, stats


def _encrypt_archive(
    tmp: Path,
    stem: str,
    tar_path: Path,
    passphrase: Optional[str],
    kdf: str,
    recipient_pubkey: Optional[str],
) -> tuple[Path, bool]:
    """Encrypt the archive when a passphrase or recipient key is configured."""
    if passphrase is None and recipient_pubkey is None:
        return tar_path, False
    enc_path = tmp / (stem + ENCRYPTED_SUFFIX)
    if kdf == "pbkdf2" and recipient_pubkey is None and passphrase is not None:
        encrypt_file(tar_path, enc_path, passphrase)
    else:
        encrypt_file(tar_path, enc_path, passphrase, kdf=kdf, recipient_pubkey=recipient_pubkey)
    tar_path.unlink(missing_ok=True)
    return enc_path, True


def _upload_archive_index(
    client: Any,
    index_doc: dict[str, Any],
    stem: str,
    folder_id: Optional[str],
    res: dict[str, Any],
    out: dict[str, Any],
) -> None:
    """Upload the `.gftidx` next to its archive; a failed index is a PARTIAL_FAILURE."""
    parent_id = folder_id or res.get("folder_id")
    if not isinstance(parent_id, str) or not parent_id.strip():
        raise GofileError(
            "PARTIAL_FAILURE",
            "Archive upload completed (file id "
            + str(res.get("file_id", "unknown"))
            + "), but its parent folder was absent from the upload response; "
            "the index was not uploaded. Check the remote folder before retrying.",
        )
    idx_bytes = json.dumps(index_doc, indent=2).encode("utf-8")
    idx_name = f"{stem}{INDEX_SUFFIX}"
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    try:
        idx_res = _upload_raw_buffer(
            client, idx_bytes, idx_name, parent_id, end, _can_stream_directly(client)
        )
    except (GofileError, OSError) as exc:
        reason = exc.code if isinstance(exc, GofileError) else "FILESYSTEM_ERROR"
        raise GofileError(
            "PARTIAL_FAILURE",
            "Archive upload completed (file id "
            + str(res.get("file_id", "unknown"))
            + "), but index upload failed ("
            + reason
            + "). The archive may be orphaned; inspect the remote folder before retrying.",
        ) from None
    out["index_file_id"] = idx_res["file_id"]
    out["indexed_members"] = index_doc["member_count"]


def archive_upload(
    client: Any,
    source_dir: Union[str, os.PathLike[str]],
    *,
    folder_id: Optional[str] = None,
    archive_name: Optional[str] = None,
    compression: str = "gz",
    with_index: bool = False,
    passphrase: Optional[str] = None,
    kdf: str = "pbkdf2",
    recipient_pubkey: Optional[str] = None,
    chunk_size: Optional[int] = None,
    workers: int = 4,
    public: bool = False,
    policy_file: Optional[str] = None,
    **selection: Any,
) -> dict[str, Any]:
    """Pack `source_dir` into `.tar.{gz,zst,xz}` or `.tar` (with optional `.gftidx` index) and upload."""
    compression = _normalize_compression(compression)
    if with_index and (
        compression not in ("none", "zst")
        or passphrase is not None
        or recipient_pubkey is not None
        or chunk_size is not None
    ):
        raise GofileError(
            "INVALID_INPUT",
            "Seekable `.gftidx` HTTP Range index requires `compression='none'` "
            "or `compression='zst'` without encryption/pack",
        )
    root = Path(source_dir).resolve()
    if not root.is_dir() or root.is_symlink():
        raise GofileError("INVALID_INPUT", "Archive upload source must be an existing directory")
    ext = _archive_extension(compression)
    stem = _archive_stem(archive_name, root.name, ext)

    with tempfile.TemporaryDirectory(prefix="gft-archive-up-") as tmp_str:
        tmp = Path(tmp_str)
        os.chmod(tmp, 0o700)
        tar_path, index_doc, stats = _build_archive(
            tmp, root, stem, compression, with_index, selection
        )
        upload_target, encrypted = _encrypt_archive(
            tmp, stem, tar_path, passphrase, kdf, recipient_pubkey
        )
        # The generated archive (tar headers, padding, optional index, and any
        # encryption envelope) is what actually crosses the wire: enforce the
        # byte cap against its real size, not the pre-build source total. The
        # `.gftidx` sidecar is a second upload in the same run, so its bytes
        # count against the cap too.
        from gofile_tool.policy import assert_bytes_planned

        upload_bytes = upload_target.stat().st_size
        if index_doc is not None:
            upload_bytes += len(json.dumps(index_doc, indent=2).encode("utf-8"))
        assert_bytes_planned(upload_bytes, policy_file)

        if chunk_size is not None:
            res = pack_upload(
                client,
                upload_target,
                folder_id=folder_id,
                chunk_size=chunk_size,
                workers=workers,
                public=public,
            )
            return {
                **res,
                "mode": "pack",
                "encrypted": encrypted,
                **stats,
            }

        res = client.upload(upload_target, folder_id=folder_id, public=public)
        out: dict[str, Any] = {
            **res,
            "mode": "single",
            "encrypted": encrypted,
            **stats,
        }
        if index_doc is not None:
            _upload_archive_index(client, index_doc, stem, folder_id, res, out)
        return out
