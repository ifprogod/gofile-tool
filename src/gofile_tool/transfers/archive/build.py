"""Deterministic archive construction, tar indexes, and seekable zstd frames."""

import gzip
import hashlib
import lzma
import os
import tarfile
from pathlib import Path
from typing import Any, Mapping

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source
from gofile_tool.transfers.upload_plan import plan_upload

from .common import _zstd_module
from .tar_safety import _safe_tar_member_rel

SUPPORTED_COMPRESSIONS = ("gz", "zst", "xz", "none")


def _write_deterministic_tar_entries(
    tf: tarfile.TarFile, root: Path, plan: Mapping[str, Any]
) -> None:
    for drel in plan["directories"]:
        ti = tarfile.TarInfo(name=drel)
        ti.type = tarfile.DIRTYPE
        ti.mode = 0o755
        ti.mtime = 0
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        tf.addfile(ti)
    for item in plan["files"]:
        rel = item["path"]
        with open_source(root / rel) as src_fh:
            st = os.fstat(src_fh.fileno())
            ti = tarfile.TarInfo(name=rel)
            ti.size = st.st_size
            ti.mtime = 0
            ti.mode = 0o755 if (st.st_mode & 0o111) else 0o644
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            tf.addfile(ti, fileobj=src_fh)


def build_tar_index(tar_path: Path) -> dict[str, Any]:
    """Scan an uncompressed `.tar` file and record exact `(offset, size, mode, sha256)` per file."""
    members: dict[str, dict[str, Any]] = {}
    with open_source(tar_path) as fh, tarfile.open(fileobj=fh, mode="r:") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = _safe_tar_member_rel(member.name).as_posix()
            fh.seek(member.offset_data)
            rem = member.size
            h = hashlib.sha256()
            while rem > 0:
                chunk = fh.read(min(1 << 20, rem))
                if not chunk:
                    raise GofileError("INTEGRITY_ERROR", f"Truncated tar data for {rel}")
                h.update(chunk)
                rem -= len(chunk)
            members[rel] = {
                "offset": member.offset_data,
                "size": member.size,
                "mode": member.mode & 0o777,
                "sha256": h.hexdigest(),
            }
    return {"index_version": 1, "member_count": len(members), "members": members}


def _normalize_compression(compression: str) -> str:
    aliases = {"gzip": "gz", "zstd": "zst"}
    return aliases.get(compression, compression)


def build_deterministic_archive(
    source_dir: Path,
    archive_path: Path,
    *,
    compression: str = "gz",
    **selection: Any,
) -> dict[str, Any]:
    """Pack regular files selected by `plan_upload` into `.tar.gz`, `.tar.zst`, `.tar.xz`, or `.tar`."""
    compression = _normalize_compression(compression)
    if compression not in SUPPORTED_COMPRESSIONS:
        raise GofileError(
            "INVALID_INPUT",
            f"Unsupported archive compression {compression!r}; choose from {SUPPORTED_COMPRESSIONS}",
        )
    root = source_dir.resolve()
    if not root.is_dir() or root.is_symlink():
        raise GofileError("INVALID_INPUT", "Archive upload source must be a directory")
    plan = plan_upload(root, recursive=True, **selection)
    sha = hashlib.sha256()
    with open(archive_path, "wb") as raw_fh:
        if compression == "gz":
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=raw_fh, mtime=0, compresslevel=6
            ) as gz:
                with tarfile.open(mode="w", fileobj=gz, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        elif compression == "zst":
            zstd = _zstd_module()
            cctx = zstd.ZstdCompressor(level=3)
            with cctx.stream_writer(raw_fh, closefd=False) as zw:
                with tarfile.open(mode="w|", fileobj=zw, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        elif compression == "xz":
            with lzma.open(raw_fh, mode="wb", preset=3) as xzw:
                with tarfile.open(mode="w", fileobj=xzw, format=tarfile.PAX_FORMAT) as tf:
                    _write_deterministic_tar_entries(tf, root, plan)
        else:
            with tarfile.open(mode="w", fileobj=raw_fh, format=tarfile.PAX_FORMAT) as tf:
                _write_deterministic_tar_entries(tf, root, plan)
        raw_fh.flush()
        os.fsync(raw_fh.fileno())
    with open_source(archive_path) as afh:
        archive_size = os.fstat(afh.fileno()).st_size
        for buf in iter(lambda: afh.read(1 << 20), b""):
            sha.update(buf)
    return {
        "compression": compression,
        "file_count": len(plan["files"]),
        "directory_count": len(plan["directories"]),
        "uncompressed_bytes": plan["total_bytes"],
        "archive_bytes": archive_size,
        "archive_sha256": sha.hexdigest(),
    }


def build_deterministic_targz(
    source_dir: Path, archive_path: Path, **selection: Any
) -> dict[str, Any]:
    """Pack regular files selected by `plan_upload` into a deterministic `.tar.gz`."""
    stats = build_deterministic_archive(source_dir, archive_path, compression="gz", **selection)
    return {k: v for k, v in stats.items() if k != "compression"}


def _file_digest_and_size(path: Path) -> tuple[str, int]:
    sha = hashlib.sha256()
    size = 0
    with open_source(path) as fh:
        for buf in iter(lambda: fh.read(1 << 20), b""):
            size += len(buf)
            sha.update(buf)
    return sha.hexdigest(), size


def _write_seekable_zstd_from_tar(
    tar_path: Path, archive_path: Path, *, frame_size: int = 1 << 20
) -> list[dict[str, Any]]:
    """Compress an uncompressed tar into independent zstd frames.

    Concatenated frames remain a regular ``.tar.zst`` stream, while the returned
    per-frame map lets clients fetch only the compressed byte ranges covering a
    requested member (true HTTP Range extraction, not a full-archive download).
    """
    if frame_size < 64 * 1024:
        raise GofileError("INVALID_INPUT", "Seekable zstd frame size must be at least 64 KiB")
    zstd = _zstd_module()
    compressor = zstd.ZstdCompressor(level=3)
    chunks: list[dict[str, Any]] = []
    compressed_offset = 0
    uncompressed_offset = 0
    with open_source(tar_path) as src, open(archive_path, "wb") as dst:
        while True:
            block = src.read(frame_size)
            if not block:
                break
            frame = compressor.compress(block)
            dst.write(frame)
            chunks.append(
                {
                    "offset": compressed_offset,
                    "compressed_size": len(frame),
                    "uncompressed_offset": uncompressed_offset,
                    "uncompressed_size": len(block),
                    "sha256": hashlib.sha256(block).hexdigest(),
                }
            )
            compressed_offset += len(frame)
            uncompressed_offset += len(block)
        dst.flush()
        os.fsync(dst.fileno())
    return chunks


def _archive_extension(compression: str) -> str:
    if compression == "gz":
        return ".tar.gz"
    if compression == "zst":
        return ".tar.zst"
    if compression == "xz":
        return ".tar.xz"
    return ".tar"
