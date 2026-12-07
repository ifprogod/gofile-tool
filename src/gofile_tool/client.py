"""Assembled Gofile client (SDK v3 with explicit typed methods, gateways, and FastCDC repo)."""

import os
from typing import Any, BinaryIO, Callable, Mapping, Optional, Union

from gofile_tool.api.contents import ContentMixin
from gofile_tool.api.dedup import clone_content, dedup_folder
from gofile_tool.api.management import ManagementMixin
from gofile_tool.api.quota import compute_quota
from gofile_tool.api.transport import Transport
from gofile_tool.jobs.lifecycle import lifecycle_audit, lifecycle_heal, lifecycle_keepalive
from gofile_tool.jobs.reconcile import reconcile_upload_job
from gofile_tool.jobs.watcher import watch_directory
from gofile_tool.transfers.archive import (
    archive_download,
    archive_extract_member,
    archive_upload,
)
from gofile_tool.transfers.download import DownloadMixin
from gofile_tool.transfers.pack import (
    DEFAULT_CHUNK_BYTES,
    pack_download,
    pack_inspect,
    pack_upload,
)
from gofile_tool.transfers.repo import (
    repo_backup,
    repo_check,
    repo_init,
    repo_restore,
    repo_snapshots,
)
from gofile_tool.transfers.stream_io import stream_download, stream_upload
from gofile_tool.transfers.sync import sync_bidirectional, sync_pull, sync_push
from gofile_tool.transfers.upload import UploadMixin


class Gofile(ManagementMixin, DownloadMixin, UploadMixin, ContentMixin, Transport):
    """Stateful Gofile client with explicit safety, retry, and deadline budgets.

    Supports `with Gofile(...) as client:` deterministic cleanup and first-class
    typed methods alongside `manage(...)`.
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
        **selection: Any,
    ) -> dict[str, Any]:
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
            **selection,
        )

    def account(self) -> dict[str, Any]:
        """Return account metadata for the configured owner token."""
        return self.manage("account")

    def quota(self) -> dict[str, Any]:
        """Return storage usage and sliding 30-day `ipTraffic` usage summary."""
        return compute_quota(self)

    def servers(self) -> dict[str, Any]:
        """Return currently advertised Gofile storage servers."""
        return self.manage("servers")

    def mkdir(self, parent_folder_id: str, name: str) -> dict[str, Any]:
        """Create a subfolder inside `parent_folder_id`."""
        return self.manage("mkdir", parent_folder_id, value=name)

    def rename(self, content_id: str, new_name: str) -> dict[str, Any]:
        """Rename owned folder or file `content_id` to `new_name`."""
        return self.manage("rename", content_id, value=new_name)

    def set_attribute(
        self, content_id: str, attribute: str, value: Any, *, recursive: bool = False
    ) -> dict[str, Any]:
        """Set a supported attribute (`description`, `tags`, `expiry`, `password`, `public`)."""
        return self.manage("set", content_id, attribute=attribute, value=value, recursive=recursive)

    def copy(
        self, contents_id: str, destination_folder_id: str, *, password: Optional[str] = None
    ) -> dict[str, Any]:
        """Copy content into `destination_folder_id`."""
        return self.manage(
            "copy", contents_id, destination=destination_folder_id, password=password
        )

    def move(self, contents_id: str, destination_folder_id: str) -> dict[str, Any]:
        """Move owned content into `destination_folder_id`."""
        return self.manage("move", contents_id, destination=destination_folder_id)

    def import_content(self, contents_id: str, *, password: Optional[str] = None) -> dict[str, Any]:
        """Import shared content into the authenticated account."""
        return self.manage("import", contents_id, password=password)

    def search(
        self,
        folder_id: str,
        query: str,
        *,
        password: Optional[str] = None,
        created_after: Optional[int] = None,
        created_before: Optional[int] = None,
    ) -> dict[str, Any]:
        """Search within `folder_id`."""
        return self.manage(
            "search",
            folder_id,
            query=query,
            password=password,
            created_after=created_after,
            created_before=created_before,
        )

    def create_direct_link(
        self, content_id: str, options: Optional[Mapping[str, Any]] = None
    ) -> dict[str, Any]:
        """Create a direct link on `content_id`."""
        return self.manage("direct-link", content_id, value=dict(options or {}))

    def update_direct_link(
        self, content_id: str, link_id: str, options: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Update direct link `link_id` on `content_id`."""
        return self.manage("update-link", content_id, link_id=link_id, value=dict(options))

    def delete_direct_link(self, content_id: str, link_id: str) -> dict[str, Any]:
        """Delete direct link `link_id` on `content_id`."""
        return self.manage("delete-link", content_id, link_id=link_id)

    def reconcile_job(
        self, job_dir: Union[str, os.PathLike[str]], *, apply: bool = False
    ) -> dict[str, Any]:
        """Inspect or repair an interrupted recursive upload journal against remote metadata."""
        return reconcile_upload_job(self, job_dir, apply=apply)

    def sync_push(
        self,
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
        self,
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
        self,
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

    def pack_upload(
        self,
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
        self,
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
        self,
        code: str,
        *,
        password: Optional[str] = None,
        verify_pubkey: Optional[str] = None,
    ) -> dict[str, Any]:
        """Inspect a remote `.gftpack` manifest without downloading data parts."""
        return pack_inspect(self, code, password=password, verify_pubkey=verify_pubkey)

    def archive_upload(
        self,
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
        self,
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
        self,
        code: str,
        member: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        *,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Extract a single file from a remote seekable `.tar.zst` + `.gftidx` archive via HTTP Range."""
        return archive_extract_member(self, code, member, outdir, password=password)

    def stream_upload(
        self,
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
        self,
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

    def dedup(
        self,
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
        self,
        source: str,
        destination_folder_id: str,
        *,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Server-side cloud copy of a public share URL/code or UUID into `destination_folder_id`."""
        return clone_content(self, source, destination_folder_id, password=password)

    def repo_init(self, folder_id: str, *, encrypted: bool = False) -> dict[str, Any]:
        """Initialize a FastCDC content-defined chunked backup repository in `folder_id`."""
        return repo_init(self, folder_id, encrypted=encrypted)

    def repo_backup(
        self,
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

    def repo_snapshots(self, folder_id: str, *, passphrase: Optional[str] = None) -> dict[str, Any]:
        """List all snapshots in the FastCDC repository stored at `folder_id`."""
        return repo_snapshots(self, folder_id, passphrase=passphrase)

    def repo_restore(
        self,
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
        self, folder_id: str, *, prune: bool = False, passphrase: Optional[str] = None
    ) -> dict[str, Any]:
        """Verify chunk integrity and optionally prune unreferenced chunks (`prune=True`)."""
        return repo_check(self, folder_id, prune=prune, passphrase=passphrase)

    def lifecycle_audit(
        self,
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
        self, folder_id: str, *, extend_seconds: int = 30 * 86400
    ) -> dict[str, Any]:
        """Extend content expiry timestamps across `folder_id`."""
        return lifecycle_keepalive(self, folder_id, extend_seconds=extend_seconds)

    def lifecycle_heal(
        self,
        local_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        *,
        workers: int = 4,
        hash_cache: Optional[Union[str, os.PathLike[str]]] = None,
    ) -> dict[str, Any]:
        """Re-upload missing/expired local mirror files back into `folder_id`."""
        return lifecycle_heal(self, local_dir, folder_id, workers=workers, hash_cache=hash_cache)

    def watch(
        self,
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
