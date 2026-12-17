"""Assembled Gofile client (SDK v3 with explicit typed methods, gateways, and FastCDC repo)."""

import os as os
from typing import Any as Any
from typing import Optional as Optional
from typing import Union as Union

from gofile_tool.api.contents import ContentMixin as ContentMixin
from gofile_tool.api.dedup import clone_content as clone_content
from gofile_tool.api.dedup import dedup_folder as dedup_folder
from gofile_tool.api.management import ManagementMixin as ManagementMixin
from gofile_tool.api.quota import compute_quota as compute_quota
from gofile_tool.api.transport import Transport as Transport
from gofile_tool.jobs.lifecycle import lifecycle_audit as lifecycle_audit
from gofile_tool.jobs.lifecycle import lifecycle_heal as lifecycle_heal
from gofile_tool.jobs.lifecycle import lifecycle_keepalive as lifecycle_keepalive
from gofile_tool.jobs.reconcile import reconcile_upload_job as reconcile_upload_job
from gofile_tool.jobs.watcher import watch_directory as watch_directory
from gofile_tool.transfers.archive import archive_download as archive_download
from gofile_tool.transfers.archive import archive_extract_member as archive_extract_member
from gofile_tool.transfers.archive import archive_upload as archive_upload
from gofile_tool.transfers.download import DownloadMixin as DownloadMixin
from gofile_tool.transfers.pack import DEFAULT_CHUNK_BYTES as DEFAULT_CHUNK_BYTES
from gofile_tool.transfers.pack import pack_download as pack_download
from gofile_tool.transfers.pack import pack_inspect as pack_inspect
from gofile_tool.transfers.pack import pack_upload as pack_upload
from gofile_tool.transfers.repo import repo_backup as repo_backup
from gofile_tool.transfers.repo import repo_check as repo_check
from gofile_tool.transfers.repo import repo_init as repo_init
from gofile_tool.transfers.repo import repo_restore as repo_restore
from gofile_tool.transfers.repo import repo_snapshots as repo_snapshots
from gofile_tool.transfers.stream_io import stream_download as stream_download
from gofile_tool.transfers.stream_io import stream_upload as stream_upload
from gofile_tool.transfers.sync import sync_bidirectional as sync_bidirectional
from gofile_tool.transfers.sync import sync_pull as sync_pull
from gofile_tool.transfers.sync import sync_push as sync_push
from gofile_tool.transfers.upload import UploadMixin as UploadMixin

from .content import ContentOps as ContentOps
from .jobs import JobsOps as JobsOps
from .pack import PackOps as PackOps
from .repo import RepoOps as RepoOps
from .sync import SyncOps as SyncOps


class Gofile(
    ManagementMixin,
    DownloadMixin,
    UploadMixin,
    ContentMixin,
    Transport,
    ContentOps,
    SyncOps,
    PackOps,
    RepoOps,
    JobsOps,
):
    """Stateful Gofile client with explicit safety, retry, and deadline budgets.

    Supports `with Gofile(...) as client:` for deterministic cleanup, and typed methods alongside
    `manage(...)`.
    """

    def upload_tree(
        self,
        source: Union[str, os.PathLike[str]],
        destination: Optional[str],
        job_dir: Optional[Union[str, os.PathLike[str]]],
        *,
        resume: bool = False,
        workers: int = 1,
        reconcile: bool = False,
        journal_backend: str = "json",
        on_event: Optional[Any] = None,
        **selection: Any,
    ) -> dict[str, Any]:
        """Upload a directory tree with a resumable journal."""
        from gofile_tool.transfers.upload_tree import upload_tree

        return upload_tree(
            self,
            source,
            destination,
            job_dir,
            resume=resume,
            workers=workers,
            reconcile=reconcile,
            journal_backend=journal_backend,
            on_event=on_event,
            **selection,
        )

    def reconcile_job(
        self, job_dir: Union[str, os.PathLike[str]], *, apply: bool = False
    ) -> dict[str, Any]:
        """Inspect or repair an interrupted recursive upload journal against remote metadata."""
        return reconcile_upload_job(self, job_dir, apply=apply)
