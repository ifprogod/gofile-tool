"""Download planning and verified concurrent transfers (up to 1024 workers & 128 segments/file)."""

import os
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import safe_destination
from gofile_tool.transfers.download_worker import MAX_SEGMENTS, _DownloadClient

MAX_DOWNLOAD_WORKERS = 1024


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
                dict(
                    file=f["name"],
                    path=str(safe_destination(root, f)),
                    size=f["size"],
                    ok=True,
                    planned=True,
                )
                for f in files
            ]
        root.mkdir(parents=True, exist_ok=True)
        options: dict[str, Any] = {"_end": end}
        if discard_on_cancel:
            options["discard_on_cancel"] = True
        if segments != 1:
            options["segments"] = segments
        if resume_segments:
            options["resume_segments"] = True
        if refresh_links:
            from gofile_tool.transfers.refresh import refresh_link

            options["_refresh"] = lambda original, deadline: refresh_link(
                self, original, deadline, password
            )
        from gofile_tool.transfers.aimd import transfer_window

        # Innermost transfer units (segments or whole files) share one window.
        transfer_window(self, workers * segments, fresh=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(lambda f: self._get_one(f, root, verify, **options), files))

    def _get_one(
        self: _DownloadClient,
        f: dict[str, Any],
        outdir: Union[str, os.PathLike[str]],
        verify: bool = True,
        *,
        segments: int = 1,
        resume_segments: bool = False,
        discard_on_cancel: bool = False,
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
            _end=_end,
            _refresh=_refresh,
        )
