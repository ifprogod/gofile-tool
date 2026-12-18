"""Pack, archive, and streaming transfer operations."""

from __future__ import annotations

import os
from typing import Any, BinaryIO, Optional, Union

from gofile_tool.transfers.archive import archive_download, archive_extract_member, archive_upload
from gofile_tool.transfers.pack import (
    DEFAULT_CHUNK_BYTES,
    pack_download,
    pack_heal,
    pack_inspect,
    pack_upload,
)
from gofile_tool.transfers.stream_io import stream_download, stream_upload

from .protocol import _OpsClient


class PackOps:
    """Pack, archive, and streaming transfer operations."""

    def pack_upload(
        self: _OpsClient,
        source_path: Union[str, os.PathLike[str]],
        *,
        folder_id: Optional[str] = None,
        chunk_size: int = DEFAULT_CHUNK_BYTES,
        workers: int = 4,
        public: bool = False,
        parity_shards: int = 0,
        sign_private_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Split a large file into verified chunks (+ optional RS parity) and upload."""
        return pack_upload(
            self,
            source_path,
            folder_id=folder_id,
            chunk_size=chunk_size,
            workers=workers,
            public=public,
            parity_shards=parity_shards,
            sign_private_key=sign_private_key,
        )

    def pack_download(
        self: _OpsClient,
        code: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        *,
        workers: int = 4,
        segments: int = 1,
        password: Optional[str] = None,
        direct_unpack: bool = False,
        verify_pubkey: Optional[str] = None,
    ) -> dict[str, Any]:
        """Download and reassemble a `.gftpack` folder with Merkle/SHA-256 verification."""
        return pack_download(
            self,
            code,
            outdir,
            workers=workers,
            segments=segments,
            password=password,
            direct_unpack=direct_unpack,
            verify_pubkey=verify_pubkey,
        )

    def pack_inspect(
        self: _OpsClient,
        code: str,
        *,
        password: Optional[str] = None,
        verify_pubkey: Optional[str] = None,
    ) -> dict[str, Any]:
        """Inspect a remote `.gftpack` manifest without downloading data parts."""
        return pack_inspect(self, code, password=password, verify_pubkey=verify_pubkey)

    def pack_heal(
        self: _OpsClient,
        code: str,
        *,
        password: Optional[str] = None,
        verify_pubkey: Optional[str] = None,
        source: str = "auto",
        source_file: Optional[Union[str, os.PathLike[str]]] = None,
        dry_run: bool = False,
        yes: bool = False,
        verify: bool = True,
        workers: int = 4,
    ) -> dict[str, Any]:
        """Re-upload the missing shards of a remote `.gftpack` from the local file or parity."""
        return pack_heal(
            self,
            code,
            password=password,
            verify_pubkey=verify_pubkey,
            source=source,
            source_file=source_file,
            dry_run=dry_run,
            yes=yes,
            verify=verify,
            workers=workers,
        )

    def archive_upload(
        self: _OpsClient,
        source_dir: Union[str, os.PathLike[str]],
        *,
        folder_id: Optional[str] = None,
        archive_name: Optional[str] = None,
        passphrase: Optional[str] = None,
        chunk_size: Optional[int] = None,
        workers: int = 4,
        public: bool = False,
        compression: str = "gz",
        with_index: bool = False,
        kdf: str = "pbkdf2",
        recipient_pubkey: Optional[str] = None,
        **selection: Any,
    ) -> dict[str, Any]:
        """Pack `source_dir` into `.tar.{gz,zst,xz}` or `.tar` (optionally `GFTENC01/02` + `gftpack`)."""
        return archive_upload(
            self,
            source_dir,
            folder_id=folder_id,
            archive_name=archive_name,
            passphrase=passphrase,
            chunk_size=chunk_size,
            workers=workers,
            public=public,
            compression=compression,
            with_index=with_index,
            kdf=kdf,
            recipient_pubkey=recipient_pubkey,
            **selection,
        )

    def archive_download(
        self: _OpsClient,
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
        """Download a remote archive and extract safely via `SafeTarExtractor`."""
        return archive_download(
            self,
            code,
            outdir,
            passphrase=passphrase,
            private_key=private_key,
            password=password,
            workers=workers,
            segments=segments,
            overwrite=overwrite,
        )

    def archive_extract_member(
        self: _OpsClient,
        code: str,
        member: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        *,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Extract a single file from a remote `.gftidx`-indexed `.tar` (or seekable `.tar.zst`) via HTTP Range."""
        return archive_extract_member(self, code, member, outdir, password=password)

    def stream_upload(
        self: _OpsClient,
        stream: BinaryIO,
        name: str,
        *,
        folder_id: Optional[str] = None,
        public: bool = False,
        timeout: Optional[float] = None,
    ) -> dict[str, Any]:
        """Stream an arbitrary binary reader directly to Gofile with zero disk staging."""
        return stream_upload(
            self, stream, name, folder_id=folder_id, public=public, timeout=timeout
        )

    def stream_download(
        self: _OpsClient,
        code: str,
        sink: BinaryIO,
        *,
        file_name: Optional[str] = None,
        password: Optional[str] = None,
        verify: bool = True,
    ) -> dict[str, Any]:
        """Stream a single Gofile file directly to `sink` while verifying size and MD5."""
        return stream_download(
            self, code, sink, file_name=file_name, password=password, verify=verify
        )
