"""Single-file download: resume, verification, and atomic publication."""

import hashlib
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union, cast

import requests

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import safe_destination
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.i18n import translate
from gofile_tool.transfers.aimd import gated, transfer_window

from .common import SEGMENT_BITMAP_SUFFIX
from .http import (
    _assert_access,
    _download_status_complete,
    _DownloadClient,
    _follow_redirects,
    _metadata,
    _response_range,
    _write_chunks,
)
from .segmented import _transfer_segmented


def _prepare_partial(
    store: SafeStore, tmp: str, identity: dict[str, Any], size: int, resumable: bool
) -> None:
    if store.size(tmp) is not None:
        try:
            previous = store.read_manifest()
        except (OSError, ValueError):
            previous = None
        if (
            not isinstance(previous, dict)
            or type(previous.get("size")) is not int
            or previous != identity
            or not resumable
        ):
            store.remove(tmp)
        else:
            partial_size = store.size(tmp)
            if partial_size is not None and partial_size > size:
                store.remove(tmp)
    store.write_manifest(identity)


def _try_segmented_download(
    client: Any,
    store: SafeStore,
    url: str,
    size: int,
    segments: int,
    end: float,
    tmp: str,
    valid: Callable[[str], bool],
    resume_segments: bool,
    resumable: bool,
    f: dict[str, Any],
    verify: bool,
    md5: Optional[str],
    warnings: list[str],
    dst: Path,
    *,
    adaptive_schedule: bool = False,
) -> Optional[dict[str, Any]]:
    """Run the segmented download path when applicable; return its result or None."""
    has_bitmap = resume_segments and resumable and store.size(SEGMENT_BITMAP_SUFFIX) is not None
    if segments <= 1 or not ((store.size(tmp) or 0) == 0 or has_bitmap):
        return None
    seg_kw: dict[str, bool] = {"resume_bitmap": True} if (resume_segments and resumable) else {}
    if adaptive_schedule:
        seg_kw["adaptive_schedule"] = True
    if not _transfer_segmented(client, store, url, size, segments, end, **seg_kw):
        return None
    if not valid(tmp):
        store.remove(tmp)
        store.remove(SEGMENT_BITMAP_SUFFIX)
        raise GofileError("INTEGRITY_ERROR", "Segmented checksum verification failed")
    if store.size("") is not None:
        raise GofileError("COLLISION", "Destination appeared during download")
    store.commit()
    return {
        "file": f["name"],
        "path": str(dst),
        "size": size,
        "ok": True,
        "md5_ok": True if verify and md5 else None,
        "segments": segments,
        "warnings": warnings,
    }


def _gofile_failure_result(
    e: GofileError,
    store: Optional[SafeStore],
    f: dict[str, Any],
    discard_on_cancel: bool,
) -> dict[str, Any]:
    """Build the failure envelope, discarding cancellable partials when requested."""
    if discard_on_cancel and e.code == "CANCELLED" and store is not None:
        # Callers that cannot resume later (e.g. a cancelled MCP call) must not
        # leave partial payloads or identity manifests behind.
        try:
            for leftover in (".part", ".part.json", SEGMENT_BITMAP_SUFFIX):
                store.remove(leftover)
        except OSError:
            pass
    return {"file": f.get("name"), "ok": False, "error": e.as_dict()}


def _os_failure_result(f: dict[str, Any]) -> dict[str, Any]:
    """Build the failure envelope for filesystem errors."""
    return {
        "file": f.get("name"),
        "ok": False,
        "error": GofileError("FILESYSTEM_ERROR", "Cannot write download output").as_dict(),
    }


def _close_store_after_transfer(
    store: Optional[SafeStore], failure_result: Optional[dict[str, Any]]
) -> None:
    """Close the store, surfacing cleanup failures only when nothing else failed."""
    if store is None:
        return
    primary_exception = sys.exc_info()[0] is not None
    try:
        store.close()
    except OSError:
        if failure_result is not None:
            failure_result.setdefault("warnings", []).append(
                translate("Download cleanup failed; resource state may be uncertain")
            )
        elif not primary_exception:
            raise


def transfer_one(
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
    """Download one file into `outdir` with verification, resume, and segmentation."""
    end = _end if _end is not None else time.monotonic() + self.deadline
    warnings: list[str] = []
    store = None
    failure_result: Optional[dict[str, Any]] = None
    try:
        _assert_access(f)
        dst = safe_destination(outdir, f)
        store = SafeStore(outdir, f).__enter__()
        url = trusted_download_url(f.get("link"))
        size, md5 = _metadata(f, verify, warnings)
        tmp = ".part"
        identity = {"id": f.get("id"), "size": size, "md5": md5}
        file_id = identity["id"]
        resumable = isinstance(file_id, str) and bool(file_id.strip())

        active_store = store

        def valid(path: str) -> bool:
            """Report whether the file at `path` has the expected size and checksum."""
            self.remaining(end)
            if active_store.size(path) != size:
                return False
            if verify and md5:
                h = hashlib.md5(usedforsecurity=False)
                with active_store.open(path) as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        self.remaining(end)
                        h.update(chunk)
                return h.hexdigest().lower() == cast(str, md5).lower()
            return True

        if store.size("") is not None:
            if valid(""):
                return {
                    "file": f["name"],
                    "path": str(dst),
                    "size": size,
                    "ok": True,
                    "skipped": True,
                    "warnings": warnings,
                }
            raise GofileError(
                "COLLISION",
                "Existing destination differs; move it or choose another output directory",
            )
        # Probe only after the existing-file skip/collision decision: a rerun
        # that would skip must not spend (or fail on) its remaining probe budget.
        if region_probe:
            from gofile_tool.transfers.region_probe import (
                pick_fastest_host,
                rewrite_link_host,
            )

            probed = pick_fastest_host(
                url,
                f.get("servers"),
                end=end,
                session=self.session,
                remaining=self.remaining,
            )
            if probed:
                url = rewrite_link_host(url, probed)
        _prepare_partial(store, tmp, identity, size, resumable)
        segmented_result = _try_segmented_download(
            self,
            store,
            url,
            size,
            segments,
            end,
            tmp,
            valid,
            resume_segments,
            resumable,
            f,
            verify,
            md5,
            warnings,
            dst,
            adaptive_schedule=adaptive_schedule,
        )
        if segmented_result is not None:
            return segmented_result

        def whole_file() -> None:
            """Download the file in one stream, resuming and refreshing links as needed."""
            nonlocal url
            attempt = 0
            refreshed = False
            while True:
                if attempt and not resumable:
                    store.remove(tmp)
                if valid(tmp):
                    return
                offset = store.size(tmp)
                if offset is None:
                    offset = 0
                if offset == size and (store.size(tmp) is not None):
                    store.remove(tmp)
                    offset = 0
                headers = {"Cookie": f"accountToken={self.token}", "Accept-Encoding": "identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                retry_after = None
                try:
                    with self.session() as s:
                        r = _follow_redirects(self, s, url, headers, end)
                        with r:
                            retry_after = r.headers.get("Retry-After")
                            if (
                                r.status_code in (401, 403)
                                and _refresh is not None
                                and not refreshed
                            ):
                                url = _refresh(f, end)
                                refreshed = True
                                continue
                            if _download_status_complete(r, store, tmp, valid):
                                return
                            offset, range_end = _response_range(r, offset, size)
                            _write_chunks(self, store, r, offset, size, range_end, end)
                    if not valid(tmp):
                        if (store.size(tmp) is not None) and store.size(tmp) == size:
                            store.remove(tmp)
                        raise GofileError(
                            "INTEGRITY_ERROR",
                            "Size or checksum verification failed",
                            retryable=True,
                        )
                    return
                except requests.RequestException:
                    error = GofileError(
                        "NETWORK_ERROR", "Download connection failed", retryable=True
                    )
                except GofileError as e:
                    error = e
                if not error.retryable or attempt == self.retries:
                    raise error
                self.pause(attempt, end, retry_after)
                attempt += 1

        gated(transfer_window(self, 1), whole_file)
        if not valid(tmp):
            raise GofileError("INTEGRITY_ERROR", "File validation failed")
        if store.size("") is not None:
            raise GofileError("COLLISION", "Destination appeared during download")
        store.commit()
        return {
            "file": f["name"],
            "path": str(dst),
            "size": size,
            "ok": True,
            "md5_ok": True if verify and md5 else None,
            "warnings": warnings,
        }
    except GofileError as e:
        failure_result = _gofile_failure_result(e, store, f, discard_on_cancel)
        return failure_result
    except OSError:
        failure_result = _os_failure_result(f)
        return failure_result
    finally:
        _close_store_after_transfer(store, failure_result)
