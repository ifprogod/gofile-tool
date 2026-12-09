"""Hardened tar extraction: member validation, dirfd writes, and limits."""

import gzip
import lzma
import tarfile
import zlib
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.source import open_source

from .common import _zstd_module
from .tar_object import _extract_tar_object
from .tar_safety import DEFAULT_MAX_MEMBER_BYTES, DEFAULT_MAX_MEMBERS, DEFAULT_MAX_TOTAL_BYTES

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


class SafeTarExtractor:
    """Hardened tar extractor blocking Zip-Slip, symlinks, hardlinks, FIFOs, and setuid bits."""

    @staticmethod
    def extract_all(
        tar_path: Path,
        dest_root: Path,
        *,
        overwrite: bool = False,
        max_members: int = DEFAULT_MAX_MEMBERS,
        max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
        max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    ) -> list[str]:
        """Extract a tar or compressed tar into `dest_root` under the given limits."""
        dest = dest_root.resolve()
        dest.mkdir(parents=True, exist_ok=True)
        limits = {
            "max_members": max_members,
            "max_total_bytes": max_total_bytes,
            "max_member_bytes": max_member_bytes,
        }
        with open_source(tar_path) as probe_fh:
            magic = probe_fh.read(4)
        zstd_error: Any = tarfile.TarError
        try:
            if magic == ZSTD_MAGIC or tar_path.name.endswith(".zst"):
                zstd = _zstd_module()
                zstd_error = getattr(zstd, "ZstdError", tarfile.TarError)
                with open_source(tar_path) as raw_fh:
                    dctx = zstd.ZstdDecompressor()
                    with dctx.stream_reader(raw_fh) as zreader:
                        with tarfile.open(mode="r|*", fileobj=zreader) as tf:
                            return _extract_tar_object(tf, dest, overwrite=overwrite, **limits)
            with tarfile.open(tar_path, mode="r:*") as tf:
                return _extract_tar_object(tf, dest, overwrite=overwrite, **limits)
        except (
            tarfile.TarError,
            EOFError,
            lzma.LZMAError,
            gzip.BadGzipFile,
            zlib.error,
            zstd_error,
        ) as exc:
            # A target that is not a (complete) tar/compressed tar is a content problem,
            # never an internal error and never a filesystem error.
            raise GofileError(
                "INTEGRITY_ERROR", f"Archive is not a valid or complete tar file: {tar_path.name}"
            ) from exc
