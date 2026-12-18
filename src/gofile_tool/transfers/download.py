"""Download planning and verified concurrent transfers (up to 1024 workers & 128 segments/file)."""

import logging
import os
import sqlite3
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Union

from gofile_tool import telemetry
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import safe_destination
from gofile_tool.transfers.download_worker import MAX_SEGMENTS, _DownloadClient

MAX_DOWNLOAD_WORKERS = 1024

log = logging.getLogger(__name__)


def _validate_download_options(workers: int, segments: int) -> None:
    """Reject worker/segment counts outside their supported bounds."""
    if (
        not isinstance(workers, int)
        or isinstance(workers, bool)
        or not 1 <= workers <= MAX_DOWNLOAD_WORKERS
    ):
        raise GofileError("INVALID_INPUT", f"workers must be between 1 and {MAX_DOWNLOAD_WORKERS}")
    if (
        not isinstance(segments, int)
        or isinstance(segments, bool)
        or not 1 <= segments <= MAX_SEGMENTS
    ):
        raise GofileError("INVALID_INPUT", f"segments must be between 1 and {MAX_SEGMENTS}")


def _reserve_download_names(root: Path, files: list[dict[str, Any]]) -> None:
    """Reject NFC/casefold collisions across destinations and their temp siblings."""
    reserved: set[str] = set()
    directories: set[str] = set()
    for f in files:
        p = safe_destination(root, f)
        parent = p.parent
        while parent != root:
            key = unicodedata.normalize("NFC", str(parent)).casefold()
            if key in reserved:
                raise GofileError("COLLISION", "Download filenames collide")
            directories.add(key)
            parent = parent.parent
        for s in ("", ".part", ".part.json", ".part.gftseg"):
            key = unicodedata.normalize("NFC", str(p)).casefold() + s
            if key in reserved or key in directories:
                raise GofileError("COLLISION", "Download filenames collide")
            reserved.add(key)


class _DownloadPlanner(_DownloadClient, Protocol):
    def info(self, code: str, *, password: Optional[str], _end: float) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...

    def walk(self, code: str, *, password: Optional[str], _end: float) -> list[dict[str, Any]]:
        """Return every file below `code` as flat records with relative paths."""
        ...

    def _get_one(
        self,
        f: dict[str, Any],
        outdir: Union[str, os.PathLike[str]],
        verify: bool = True,
        *,
        segments: int = 1,
        _end: Optional[float] = None,
        _refresh: Optional[Callable[[dict[str, Any], float], str]] = None,
    ) -> dict[str, Any]: ...


def _cache_hit(
    blob_store: Any,
    f: dict[str, Any],
    root: Path,
    client: Any = None,
    *,
    end: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    """Materialize `f` from the blob cache when its source was downloaded before.

    Returns the result record on a hit, or `None` to run the network path (unknown
    source, missing blob, an existing destination, a store collision, a stale
    access decision, or blob bytes that no longer match their pinned SHA-256).

    When `client` is given, cancellation and the transfer deadline are honored
    during the copy exactly as on the network path.
    """
    import hashlib

    from gofile_tool.errors import GofileError as _GofileError
    from gofile_tool.filesystem.store import SafeStore
    from gofile_tool.transfers.download_worker.common import SEGMENT_BITMAP_SUFFIX

    # A cached child the API marks denied or frozen must fail the same way the
    # uncached path does; serving it here would turn ACCESS_DENIED/CONTENT_FROZEN
    # into a silent success.
    if f.get("canAccess") is False or f.get("isFrozen"):
        return None
    try:
        source_id = f.get("id")
        if not isinstance(source_id, str) or not source_id:
            return None
        sha = blob_store.lookup_source(source_id)
        if not sha or not blob_store.has_blob(sha):
            return None
        dst = safe_destination(root, f)
        # Reuse the caller's absolute transfer deadline when given: a fresh
        # `monotonic() + client.deadline` budget here could outlive the run
        # that scheduled the cache copy.
        deadline = (
            end
            if end is not None
            else time.monotonic() + float(getattr(client, "deadline", 3600.0) or 3600.0)
        )
        with SafeStore(root, f) as store:
            if store.size("") is not None:
                return None
            blob = blob_store.blob_path(sha)
            hasher = hashlib.sha256()
            with store.open(".part", "wb") as out, open(blob, "rb") as src:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    if client is not None:
                        # Raises CANCELLED/DEADLINE; the copy must not keep
                        # reading (or publish) once the transfer is over.
                        client.remaining(deadline)
                    hasher.update(chunk)
                    out.write(chunk)
            if hasher.hexdigest() != str(sha):
                # Corrupt blob (size may be unchanged): fall through to the
                # network path instead of publishing bad bytes.
                return None
            store.remove(SEGMENT_BITMAP_SUFFIX)
            store.commit()
    except _GofileError as exc:
        if getattr(exc, "code", "") in ("CANCELLED", "DEADLINE"):
            raise
        # A collision or unsafe destination is the network path's decision to
        # make; the download proceeds exactly as without the cache.
        return None
    except OSError:
        # Unreadable blob or failed write: same fallback as above.
        return None
    try:
        blob_store.touch(str(sha))
    except (OSError, sqlite3.Error) as exc:
        # The destination is already published: a locked or full state dir
        # (flock as OSError, SQLite as sqlite3.Error) must not fail a
        # successful cache hit (same policy as `_cache_fill`).
        log.warning("blob cache touch failed for %s: %s", sha, exc)
    return {
        "file": f["name"],
        "path": str(dst),
        "size": f.get("size"),
        "ok": True,
        "cached": True,
        "warnings": [],
    }


def _cache_fill(blob_store: Any, f: dict[str, Any], result: dict[str, Any]) -> None:
    """Store a verified download in the blob cache; failures only warn."""
    import sqlite3

    from gofile_tool.errors import GofileError
    from gofile_tool.i18n import translate

    path = result.get("path")
    if not isinstance(path, str) or not path:
        return
    try:
        blob_store.put_file(path, source_id=f.get("id") if isinstance(f.get("id"), str) else None)
    except (OSError, ValueError, GofileError, sqlite3.Error) as exc:
        result.setdefault("warnings", []).append(translate(f"Blob cache fill failed: {exc}"))


class DownloadMixin:
    """Plan and run verified concurrent downloads into a local directory."""

    def download(
        self: _DownloadPlanner,
        code: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        workers: int = 4,
        verify: bool = True,
        password: Optional[str] = None,
        *,
        segments: int = 1,
        resume_segments: bool = False,
        discard_on_cancel: bool = False,
        dry_run: bool = False,
        refresh_links: bool = False,
        use_cache: bool = False,
        cache_size: Optional[int] = None,
        policy_file: Optional[str] = None,
        adaptive_schedule: bool = False,
        region_probe: bool = False,
        **selection: Any,
    ) -> list[dict[str, Any]]:
        """Download a file or folder into `outdir` and return one record per file."""
        _validate_download_options(workers, segments)
        from gofile_tool.transfers.planning import select_files

        select_files([], **selection)
        end = time.monotonic() + self.deadline
        files = self.walk(code, password=password, _end=end)
        files = select_files(files, **selection)
        root = Path(outdir).resolve()

        _reserve_download_names(root, files)
        if dry_run:
            if any("size" not in f for f in files):
                raise GofileError("SCHEMA_ERROR", "Missing or invalid file size")
            return [
                {
                    "file": f["name"],
                    "path": str(safe_destination(root, f)),
                    "size": f["size"],
                    "ok": True,
                    "planned": True,
                }
                for f in files
            ]
        root.mkdir(parents=True, exist_ok=True)
        from gofile_tool.policy import assert_bytes_planned

        # The walk already produced per-file sizes, so the policy cap costs no extra I/O.
        planned_total = sum(int(f.get("size") or 0) for f in files)
        assert_bytes_planned(planned_total, policy_file)
        options: dict[str, Any] = {"_end": end}
        if discard_on_cancel:
            options["discard_on_cancel"] = True
        if segments != 1:
            options["segments"] = segments
        if resume_segments:
            options["resume_segments"] = True
        if adaptive_schedule:
            options["adaptive_schedule"] = True
        if region_probe:
            options["region_probe"] = True
        if refresh_links:
            from gofile_tool.transfers.refresh import refresh_link

            options["_refresh"] = lambda original, deadline: refresh_link(
                self, original, deadline, password
            )
        from gofile_tool.transfers.aimd import transfer_window

        blob_store = None
        if use_cache:
            from gofile_tool.cache import BlobStore

            blob_store = BlobStore(max_bytes=cache_size)

        def one(f: dict[str, Any]) -> dict[str, Any]:
            if blob_store is not None:
                hit = _cache_hit(blob_store, f, root, client=self, end=end)
                if hit is not None:
                    return hit
            started = time.monotonic()
            result = self._get_one(f, root, verify, **options)
            if result.get("ok") and not result.get("skipped"):
                telemetry.append_event(
                    "download",
                    bytes=int(result.get("size") or 0),
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            if blob_store is not None and verify and result.get("ok"):
                _cache_fill(blob_store, f, result)
            return result

        # Innermost transfer units (segments or whole files) share one window.
        transfer_window(self, workers * segments, fresh=True)
        telemetry.begin_session("download", planned_total)
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                return list(pool.map(one, files))
        finally:
            telemetry.end_session()
            if blob_store is not None:
                blob_store.close()

    def _get_one(
        self: _DownloadClient,
        f: dict[str, Any],
        outdir: Union[str, os.PathLike[str]],
        verify: bool = True,
        *,
        segments: int = 1,
        resume_segments: bool = False,
        discard_on_cancel: bool = False,
        adaptive_schedule: bool = False,
        region_probe: bool = False,
        _end: Optional[float] = None,
        _refresh: Optional[Callable[[dict[str, Any], float], str]] = None,
    ) -> dict[str, Any]:
        from gofile_tool.transfers.download_worker import transfer_one

        return transfer_one(
            self,
            f,
            outdir,
            verify,
            segments=segments,
            resume_segments=resume_segments,
            discard_on_cancel=discard_on_cancel,
            adaptive_schedule=adaptive_schedule,
            region_probe=region_probe,
            _end=_end,
            _refresh=_refresh,
        )
