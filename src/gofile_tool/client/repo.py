"""Deduplication and FastCDC repository operations."""

from __future__ import annotations

import os
from typing import Any, Optional, Union

from gofile_tool.api.dedup import clone_content, dedup_folder
from gofile_tool.transfers.repo import (
    repo_backup,
    repo_check,
    repo_init,
    repo_restore,
    repo_snapshots,
)

from .protocol import _OpsClient


class RepoOps:
    """Deduplication and FastCDC repository operations."""

    def dedup(
        self: _OpsClient,
        folder_id: str,
        *,
        recursive: bool = True,
        same_name: bool = False,
        apply: bool = False,
    ) -> dict[str, Any]:
        """Audit (and optionally prune when `apply=True`) duplicate files in `folder_id`."""
        return dedup_folder(
            self,
            folder_id,
            recursive=recursive,
            same_name=same_name,
            apply=apply,
        )

    def clone(
        self: _OpsClient,
        source: str,
        destination_folder_id: str,
        *,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Server-side cloud copy of a public share URL/code or UUID into `destination_folder_id`."""
        return clone_content(self, source, destination_folder_id, password=password)

    def repo_init(self: _OpsClient, folder_id: str, *, encrypted: bool = False) -> dict[str, Any]:
        """Initialize a FastCDC content-defined chunked backup repository in `folder_id`."""
        return repo_init(self, folder_id, encrypted=encrypted)

    def repo_backup(
        self: _OpsClient,
        source_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        tag: str = "",
        passphrase: Optional[str] = None,
        sign_private_key: Optional[str] = None,
        workers: int = 4,
        **selection: Any,
    ) -> dict[str, Any]:
        """Create a deduplicated FastCDC backup snapshot of `source_dir` in `folder_id`."""
        return repo_backup(
            self,
            source_dir,
            folder_id,
            tag=tag,
            passphrase=passphrase,
            sign_private_key=sign_private_key,
            workers=workers,
            **selection,
        )

    def repo_snapshots(
        self: _OpsClient, folder_id: str, *, passphrase: Optional[str] = None
    ) -> dict[str, Any]:
        """List all snapshots in the FastCDC repository stored at `folder_id`."""
        return repo_snapshots(self, folder_id, passphrase=passphrase)

    def repo_restore(
        self: _OpsClient,
        folder_id: str,
        snapshot_id: str,
        outdir: Union[str, os.PathLike[str]],
        *,
        passphrase: Optional[str] = None,
        verify_pubkey: Optional[str] = None,
        workers: int = 4,
    ) -> dict[str, Any]:
        """Restore `snapshot_id` (or `'latest'`) from `folder_id` into `outdir`."""
        return repo_restore(
            self,
            folder_id,
            snapshot_id,
            outdir,
            passphrase=passphrase,
            verify_pubkey=verify_pubkey,
            workers=workers,
        )

    def repo_check(
        self: _OpsClient, folder_id: str, *, prune: bool = False, passphrase: Optional[str] = None
    ) -> dict[str, Any]:
        """Verify chunk integrity and optionally prune unreferenced chunks (`prune=True`)."""
        return repo_check(self, folder_id, prune=prune, passphrase=passphrase)
