"""Incremental push, pull, and bidirectional synchronisation."""

from __future__ import annotations

import os
from typing import Any, Optional, Union

from gofile_tool.transfers.sync import sync_bidirectional, sync_pull, sync_push

from .protocol import _OpsClient


class SyncOps:
    """Incremental push, pull, and bidirectional synchronisation."""

    def sync_push(
        self: _OpsClient,
        source_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        workers: int = 4,
        dry_run: bool = False,
        mirror: bool = False,
        hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
        **selection: Any,
    ) -> dict[str, Any]:
        """Incrementally push new/changed local files into `folder_id`."""
        return sync_push(
            self,
            source_dir,
            folder_id,
            workers=workers,
            dry_run=dry_run,
            mirror=mirror,
            hash_cache=hash_cache,
            **selection,
        )

    def sync_bidirectional(
        self: _OpsClient,
        local_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        workers: int = 4,
        segments: int = 1,
        password: Optional[str] = None,
        dry_run: bool = False,
        hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
        **selection: Any,
    ) -> dict[str, Any]:
        """Two-way merge between `local_dir` and owned `folder_id` (remote-only files kept)."""
        return sync_bidirectional(
            self,
            local_dir,
            folder_id,
            workers=workers,
            segments=segments,
            password=password,
            dry_run=dry_run,
            hash_cache=hash_cache,
            **selection,
        )

    def sync_pull(
        self: _OpsClient,
        remote_code: str,
        local_dir: Union[str, os.PathLike[str]],
        *,
        workers: int = 4,
        segments: int = 1,
        password: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Incrementally pull missing remote files from `remote_code` into `local_dir`."""
        return sync_pull(
            self,
            remote_code,
            local_dir,
            workers=workers,
            segments=segments,
            password=password,
            dry_run=dry_run,
        )
