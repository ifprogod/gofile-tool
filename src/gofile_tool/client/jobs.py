"""Lifecycle maintenance and directory watching."""

from __future__ import annotations

import os
from typing import Any, Callable, Optional, Union

from gofile_tool.jobs.lifecycle import lifecycle_audit, lifecycle_heal, lifecycle_keepalive
from gofile_tool.jobs.watcher import watch_directory

from .protocol import _OpsClient


class JobsOps:
    """Lifecycle maintenance and directory watching."""

    def lifecycle_audit(
        self: _OpsClient,
        folder_id: str,
        *,
        warn_within_seconds: int = 7 * 86400,
        local_mirror: Optional[Union[str, os.PathLike[str]]] = None,
    ) -> dict[str, Any]:
        """Audit folder expiry timestamps and optional local mirror drift."""
        return lifecycle_audit(
            self,
            folder_id,
            warn_within_seconds=warn_within_seconds,
            local_mirror=local_mirror,
        )

    def lifecycle_keepalive(
        self: _OpsClient, folder_id: str, *, extend_seconds: int = 30 * 86400
    ) -> dict[str, Any]:
        """Extend content expiry timestamps across `folder_id`."""
        return lifecycle_keepalive(self, folder_id, extend_seconds=extend_seconds)

    def lifecycle_heal(
        self: _OpsClient,
        local_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        workers: int = 4,
        hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
    ) -> dict[str, Any]:
        """Re-upload missing/expired local mirror files back into `folder_id`."""
        return lifecycle_heal(self, local_dir, folder_id, workers=workers, hash_cache=hash_cache)

    def watch(
        self: _OpsClient,
        local_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        interval: float = 2.0,
        max_cycles: int = 1,
        workers: int = 4,
        hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
        **selection: Any,
    ) -> dict[str, Any]:
        """Poll `local_dir` for changes and incrementally sync to `folder_id`."""
        return watch_directory(
            self,
            local_dir,
            folder_id,
            interval=interval,
            max_cycles=max_cycles,
            workers=workers,
            hash_cache=hash_cache,
            on_error=on_error,
            **selection,
        )
