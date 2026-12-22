"""Single-member extraction from a remote seekable archive over HTTP ranges."""

import hashlib
import json
import os
import time
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import (
    component,
    printable_name,
    safe_destination,
    trusted_download_url,
)
from gofile_tool.filesystem.store import SafeStore
from gofile_tool.transfers.fetch import FetchState, fetch_with_retries, transient_status_error

from .common import INDEX_SUFFIX, _zstd_module
from .tar_safety import _safe_tar_member_rel


def _iter_exact_frames(chunks: Any, sizes: list[int]) -> Any:
    """Re-frame a network byte stream into exact compressed frame payloads."""
    buffer = bytearray()
    targets = iter(sizes)
    target = next(targets, None)
    for chunk in chunks:
        if not chunk:
            continue
        buffer.extend(chunk)
        while target is not None and len(buffer) >= target:
            yield bytes(buffer[:target])
            del buffer[:target]
            target = next(targets, None)
    if target is not None:
        raise GofileError("INTEGRITY_ERROR", "Truncated HTTP Range member payload")


def archive_extract_member(
    client: Any,
    code: str,
    member_path: str,
    outdir: Union[str, os.PathLike[str]] = ".",
    *,
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Extract one member from a remote `.gftidx`-indexed tar via HTTP Range."""
    # Uncompressed indexes need one byte range; seekable zstd indexes fetch
    # only the independent frames covering the requested member.

    norm_member = _safe_tar_member_rel(member_path).as_posix()
    dest_root = Path(outdir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    if not client.token:
        client.new_account()
    end = time.monotonic() + float(getattr(client, "deadline", 600))
    files = client.walk(code, password=password, _end=end)
    idx_items = [f for f in files if str(f.get("name", "")).endswith(INDEX_SUFFIX)]
    if len(idx_items) != 1:
        _raise_index_selection_error(idx_items)

    idx_url = trusted_download_url(idx_items[0].get("link"))
    headers = {"Cookie": f"accountToken={client.token}", "Accept-Encoding": "identity"}

    def fetch_index(state: FetchState) -> Any:
        """Fetch and decode the remote archive index."""
        with client.session() as s:
            with s.get(
                idx_url, headers=headers, timeout=client.remaining(end), allow_redirects=True
            ) as r:
                state.retry_after = r.headers.get("Retry-After")
                if r.status_code != 200:
                    raise transient_status_error(r.status_code, "Archive index fetch")
                return json.loads(r.content.decode("utf-8"))

    idx_doc = fetch_with_retries(client, end, fetch_index, "Archive index fetch")

    tar_stem = str(idx_items[0]["name"])[: -len(INDEX_SUFFIX)]
    tar_items = [f for f in files if f.get("name") == tar_stem]
    if len(tar_items) != 1:
        raise GofileError("NOT_FOUND", f"Indexed tar archive not found: {tar_stem}")

    entry = (idx_doc.get("members") or {}).get(norm_member)
    if not isinstance(entry, dict):
        raise GofileError("NOT_FOUND", f"Member {norm_member!r} not found in archive index")

    offset = int(entry["offset"])
    size = int(entry["size"])
    expected_sha = str(entry["sha256"])

    parts = [component(p) for p in PurePosixPath(norm_member).parts]
    fmeta = {"name": parts[-1], "_parts": parts[:-1]}
    final_path = safe_destination(dest_root, fmeta)
    if final_path.exists():
        raise GofileError("COLLISION", f"Destination already exists: {final_path}")

    tar_url = trusted_download_url(tar_items[0].get("link"))
    compression, frame_entries = _select_compression_frames(idx_doc, offset, size)

    member_sha = _stream_member_to_store(
        client,
        end,
        tar_url,
        headers,
        offset,
        size,
        expected_sha,
        compression,
        frame_entries,
        dest_root,
        fmeta,
    )
    os.chmod(final_path, int(entry.get("mode") or 0o644) & 0o777)
    return {
        "ok": True,
        "member": norm_member,
        "path": str(final_path),
        "size": size,
        "sha256": member_sha,
        "verified": True,
    }


def _raise_index_selection_error(idx_items: list[dict[str, Any]]) -> NoReturn:
    """Explain which `.gftidx` selection rule the remote folder violated."""
    if idx_items:
        names = ", ".join(sorted(printable_name(f.get("name")) for f in idx_items)[:5])
        raise GofileError(
            "INVALID_INPUT",
            f"Remote folder contains {len(idx_items)} `.gftidx.json` indexes ({names}); "
            "pass the folder id that holds exactly one archive and its index",
        )
    raise GofileError(
        "NOT_FOUND",
        "Remote folder does not contain a `.gftidx.json` index; "
        "pass the folder id that holds the archive and its index",
    )


def _select_compression_frames(
    idx_doc: dict[str, Any], offset: int, size: int
) -> tuple[str, list[dict[str, Any]]]:
    """Resolve the archive compression and the zstd frames covering the member."""
    compression = str(idx_doc.get("compression") or "none")
    frame_entries: list[dict[str, Any]] = []
    if compression == "zst":
        raw_frames = idx_doc.get("chunks")
        if not isinstance(raw_frames, list) or not raw_frames:
            raise GofileError("SCHEMA_ERROR", "Seekable zstd index has no frame map")
        uncompressed_end = offset + size
        for item in raw_frames:
            if not isinstance(item, dict):
                raise GofileError("SCHEMA_ERROR", "Malformed zstd frame map entry")
            frame_entries.append(item)
        selected: list[dict[str, Any]] = []
        for item in frame_entries:
            frame_start = int(item["uncompressed_offset"])
            frame_end = frame_start + int(item["uncompressed_size"])
            if frame_start < uncompressed_end and frame_end > offset:
                selected.append(item)
        if size > 0 and not selected:
            raise GofileError("INTEGRITY_ERROR", "Member has no covering zstd frames")
        frame_entries = selected
    elif compression != "none":
        raise GofileError("INVALID_INPUT", f"Unsupported `.gftidx` compression {compression!r}")
    return compression, frame_entries


def _stream_member_to_store(
    client: Any,
    end: float,
    tar_url: str,
    headers: dict[str, str],
    offset: int,
    size: int,
    expected_sha: str,
    compression: str,
    frame_entries: list[dict[str, Any]],
    dest_root: Path,
    fmeta: dict[str, Any],
) -> str:
    """Range-fetch the member into a SafeStore `.part`, verify it, and commit.

    Returns the verified member SHA-256 hex digest.
    """
    with SafeStore(dest_root, fmeta) as store:
        try:
            with store.open(".part", "wb") as out_fh:
                written = 0
                if size > 0 and compression == "zst":
                    first = frame_entries[0]
                    last = frame_entries[-1]
                    range_start = int(first["offset"])
                    range_end = int(last["offset"]) + int(last["compressed_size"]) - 1
                    range_headers = {**headers, "Range": f"bytes={range_start}-{range_end}"}
                    zstd = _zstd_module()
                    dctx = zstd.ZstdDecompressor()
                    frame_sizes = [int(item["compressed_size"]) for item in frame_entries]

                    def fetch_frames(state: FetchState) -> tuple[int, str]:
                        """Fetch, verify, and write the zstd frames covering the member."""
                        # Each attempt restarts from the first covering frame so a replay
                        # never appends to a partially written member.
                        out_fh.seek(0)
                        out_fh.truncate()
                        digest = hashlib.sha256()
                        count = 0
                        with client.session() as s:
                            with s.get(
                                tar_url,
                                headers=range_headers,
                                stream=True,
                                timeout=client.remaining(end),
                                allow_redirects=True,
                            ) as r:
                                state.retry_after = r.headers.get("Retry-After")
                                if r.status_code != 206:
                                    raise transient_status_error(
                                        r.status_code, "Archive member range fetch"
                                    )
                                framed = _iter_exact_frames(
                                    r.iter_content(client.limiter.read_size()), frame_sizes
                                )
                                for meta, frame in zip(frame_entries, framed):
                                    client.remaining(end)
                                    client.limiter.consume(
                                        len(frame), end, getattr(client, "cancel_event", None)
                                    )
                                    try:
                                        plain = dctx.decompress(frame)
                                    except Exception:
                                        raise GofileError(
                                            "INTEGRITY_ERROR", "Invalid compressed zstd frame"
                                        ) from None
                                    frame_plain_offset = int(meta["uncompressed_offset"])
                                    if len(plain) != int(meta["uncompressed_size"]) or (
                                        hashlib.sha256(plain).hexdigest() != str(meta["sha256"])
                                    ):
                                        raise GofileError(
                                            "INTEGRITY_ERROR",
                                            "Compressed frame failed verification",
                                        )
                                    take_start = max(offset, frame_plain_offset)
                                    take_end = min(
                                        offset + size,
                                        frame_plain_offset + len(plain),
                                    )
                                    if take_start < take_end:
                                        piece = plain[
                                            take_start - frame_plain_offset : take_end
                                            - frame_plain_offset
                                        ]
                                        digest.update(piece)
                                        out_fh.write(piece)
                                        count += len(piece)
                        if count != size:
                            raise GofileError(
                                "INTEGRITY_ERROR", "Truncated HTTP Range member payload"
                            )
                        return count, digest.hexdigest()

                    written, member_sha = fetch_with_retries(
                        client, end, fetch_frames, "Archive member range fetch"
                    )
                elif size > 0:
                    range_headers = {
                        **headers,
                        "Range": f"bytes={offset}-{offset + size - 1}",
                    }

                    def fetch_member(state: FetchState) -> tuple[int, str]:
                        """Fetch one byte range of the archive and write the member bytes."""
                        out_fh.seek(0)
                        out_fh.truncate()
                        digest = hashlib.sha256()
                        count = 0
                        with client.session() as s:
                            with s.get(
                                tar_url,
                                headers=range_headers,
                                stream=True,
                                timeout=client.remaining(end),
                                allow_redirects=True,
                            ) as r:
                                state.retry_after = r.headers.get("Retry-After")
                                if r.status_code != 206:
                                    raise transient_status_error(
                                        r.status_code, "Archive member range fetch"
                                    )
                                for chunk in r.iter_content(client.limiter.read_size()):
                                    client.remaining(end)
                                    if chunk:
                                        client.limiter.consume(
                                            len(chunk), end, getattr(client, "cancel_event", None)
                                        )
                                        digest.update(chunk)
                                        out_fh.write(chunk)
                                        count += len(chunk)
                        if count != size:
                            raise GofileError(
                                "INTEGRITY_ERROR", "Truncated HTTP Range member payload"
                            )
                        return count, digest.hexdigest()

                    written, member_sha = fetch_with_retries(
                        client, end, fetch_member, "Archive member range fetch"
                    )
                else:
                    member_sha = hashlib.sha256(b"").hexdigest()
                out_fh.flush()
                os.fsync(out_fh.fileno())
            if member_sha != expected_sha:
                store.remove(".part")
                raise GofileError("INTEGRITY_ERROR", "Extracted member failed SHA-256 verification")
            store.commit()
        except BaseException:
            store.remove(".part")
            raise
    return member_sha
