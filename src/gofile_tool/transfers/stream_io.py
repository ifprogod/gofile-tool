"""UNIX pipe streaming without local disk (`stream-upload` from stdin, `stream-download` to stdout).

Uploads pipe data such as `zfs send`, `pg_dump`, or `tar -czf -` over HTTP chunked multipart upload
while computing SHA-256 and MD5 in flight; downloads stream remote files to stdout and verify byte
length and MD5 at EOF.
"""

import hashlib
import secrets
import time
from collections.abc import Iterator
from typing import Any, BinaryIO, Optional, cast

import requests

from gofile_tool.api.transport import decode_response, network_failure_message
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code, trusted_download_url
from gofile_tool.transfers.download_worker import _assert_access, _follow_redirects, _metadata
from gofile_tool.transfers.upload import UPLOAD_URL, _validated_upload_response
from gofile_tool.transfers.upload_regions import REGIONAL_UPLOAD_URLS, probe_fastest_region


def _multipart_chunk_generator(
    stream: BinaryIO,
    filename: str,
    token: str,
    folder_id: Optional[str],
    client: Any,
    end: float,
    stats: dict[str, Any],
) -> Iterator[bytes]:
    boundary = "----gftstream" + secrets.token_hex(16)
    stats["content_type"] = f"multipart/form-data; boundary={boundary}"
    b_bytes = boundary.encode("ascii")

    if folder_id:
        yield (
            b"--"
            + b_bytes
            + b'\r\nContent-Disposition: form-data; name="folderId"\r\n\r\n'
            + folder_id.encode("utf-8")
            + b"\r\n"
        )
    yield (
        b"--"
        + b_bytes
        + b'\r\nContent-Disposition: form-data; name="token"\r\n\r\n'
        + token.encode("utf-8")
        + b"\r\n"
    )
    safe_name = filename.replace('"', "_").replace("\r", "").replace("\n", "")
    yield (
        b"--"
        + b_bytes
        + f'\r\nContent-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode()
    )

    sha = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)
    total = 0
    while True:
        client.remaining(end)
        chunk = stream.read(1 << 20)
        if not chunk:
            break
        if not isinstance(chunk, (bytes, bytearray)):
            raise GofileError("INVALID_INPUT", "stream_upload requires a binary stream")
        raw = bytes(chunk)
        total += len(raw)
        sha.update(raw)
        md5.update(raw)
        client.limiter.consume(len(raw), end, getattr(client, "cancel_event", None))
        yield raw

    stats["size"] = total
    stats["sha256"] = sha.hexdigest()
    stats["md5"] = md5.hexdigest()
    yield b"\r\n--" + b_bytes + b"--\r\n"


def _resolve_upload_target(client: Any, end: float) -> str:
    """Resolve the upload endpoint for the client's region policy."""
    region = getattr(client, "upload_region", "auto")
    if region == "auto":
        return UPLOAD_URL
    if region == "fastest":
        cached = getattr(client, "_resolved_upload_url", None)
        if not isinstance(cached, str) or not cached:
            _, cached = probe_fastest_region(
                client.session, timeout=min(4.0, client.remaining(end))
            )
            client._resolved_upload_url = cached
        return cached
    return REGIONAL_UPLOAD_URLS[region]


def _verify_stream_result(
    j: dict[str, Any],
    stats: dict[str, Any],
    *,
    clean_name: str,
    public: bool,
    norm_folder: Optional[str],
    client: Any,
) -> dict[str, Any]:
    """Verify streamed size/MD5 against the service response and build the result."""
    d, page, code = _validated_upload_response(j)
    remote_size = d.get("size")
    if remote_size is not None and remote_size != stats["size"]:
        raise GofileError("INTEGRITY_ERROR", "Streamed byte count does not match remote file size")
    remote_md5 = d.get("md5")
    verified = False
    if isinstance(remote_md5, str) and remote_md5:
        if remote_md5.lower() != stats["md5"]:
            raise GofileError("INTEGRITY_ERROR", "Streamed MD5 does not match remote file MD5")
        verified = True

    result: dict[str, Any] = {
        "ok": True,
        "file_id": d["id"],
        "name": d.get("name") or clean_name,
        "size": stats["size"],
        "sha256": stats["sha256"],
        "md5": remote_md5 or stats["md5"],
        "verified_remote": verified,
        "page": page,
        "public": None,
        "public_requested": public,
    }
    if public:
        parent_id = d.get("parentFolder") if isinstance(d.get("parentFolder"), str) else norm_folder
        client.set_public(d["id"], code, parent_id)
        result["public"] = True
        if page or code:
            result["link"] = page or f"https://gofile.io/d/{code}"
    return result


def stream_upload(
    client: Any,
    stream: BinaryIO,
    name: str,
    *,
    folder_id: Optional[str] = None,
    public: bool = False,
    timeout: Optional[float] = None,
) -> dict[str, Any]:
    """Stream `stream` directly to Gofile with zero disk staging and post-EOF MD5 verification."""
    clean_name = component(name)
    end = time.monotonic() + (timeout or client.deadline)
    if not client.token:
        client.new_account(end=end)
    norm_folder = normalize_code(folder_id) if folder_id else None

    target_url = _resolve_upload_target(client, end)

    seekable = bool(getattr(stream, "seekable", lambda: False)())
    attempt = 0
    while True:
        stats: dict[str, Any] = {}
        body_iter = _multipart_chunk_generator(
            stream, clean_name, cast(str, client.token), norm_folder, client, end, stats
        )
        # Prime first header frame so `stats["content_type"]` is populated before headers are sent.
        first_frame = next(body_iter)

        def _chained(
            first_frame: bytes = first_frame, body_iter: Iterator[bytes] = body_iter
        ) -> Iterator[bytes]:
            yield first_frame
            yield from body_iter

        retry_after = None
        with client.session() as s:
            try:
                with s.post(
                    target_url,
                    data=_chained(),
                    headers={
                        "Content-Type": stats["content_type"],
                        "Authorization": "Bearer " + cast(str, client.token),
                    },
                    timeout=client.remaining(end),
                    allow_redirects=False,
                ) as r:
                    retry_after = r.headers.get("Retry-After")
                    j = decode_response(r)
                break
            except requests.ConnectTimeout:
                error = GofileError(
                    "NETWORK_ERROR",
                    "Stream upload connection timed out before any data was sent",
                    retryable=True,
                )
            except requests.RequestException:
                raise GofileError(
                    "NETWORK_ERROR",
                    "Stream upload failed; completion is unknown. "
                    "No automatic replay was attempted.",
                ) from None
            except GofileError as e:
                if not e.retryable:
                    raise
                error = e
        if attempt >= getattr(client, "retries", 0) or not seekable:
            raise GofileError(
                error.code,
                f"{error} (stream upload gave up after {attempt + 1} attempt(s))",
                retryable=error.retryable,
                http_status=error.http_status,
                api_status=error.api_status,
            ) from None
        client.pause(attempt, end, retry_after)
        attempt += 1
        stream.seek(0)

    return _verify_stream_result(
        j,
        stats,
        clean_name=clean_name,
        public=public,
        norm_folder=norm_folder,
        client=client,
    )


def _select_stream_target(files: list[dict[str, Any]], file_name: Optional[str]) -> dict[str, Any]:
    """Filter the walk to exactly one file for streaming; raise otherwise."""
    if file_name is not None:
        wanted = component(file_name)
        files = [f for f in files if component(f.get("name")) == wanted]
    if not files:
        raise GofileError("NOT_FOUND", "No matching file found for stream-download")
    if len(files) > 1:
        names = ", ".join(str(f.get("name")) for f in files[:5])
        raise GofileError(
            "INVALID_INPUT",
            f"Folder contains {len(files)} files ({names}); pass --file NAME to pick one",
        )
    return files[0]


def _stream_to_sink(
    client: Any,
    r: Any,
    sink: BinaryIO,
    size: int,
    end: float,
    md5: Any,
    sha: Any,
) -> int:
    """Relay the response body into `sink`, enforcing size, rate, and digest updates."""
    written = 0
    try:
        for chunk in r.iter_content(client.limiter.read_size()):
            client.remaining(end)
            if chunk:
                written += len(chunk)
                if written > size:
                    raise GofileError("INTEGRITY_ERROR", "Stream exceeded advertised size")
                client.limiter.consume(len(chunk), end, getattr(client, "cancel_event", None))
                md5.update(chunk)
                sha.update(chunk)
                sink.write(chunk)
    except requests.RequestException as exc:
        # A read timeout is an OSError subclass; classify it as a network failure
        # instead of letting the CLI boundary mistake it for a filesystem error.
        raise GofileError(
            "NETWORK_ERROR",
            network_failure_message(exc),
            retryable=True,
        ) from None
    sink.flush()
    return written


def stream_download(
    client: Any,
    code: str,
    sink: BinaryIO,
    *,
    file_name: Optional[str] = None,
    password: Optional[str] = None,
    verify: bool = True,
) -> dict[str, Any]:
    """Stream a single Gofile file directly to `sink` (`stdout`) and verify size + MD5."""
    end = time.monotonic() + client.deadline
    if not client.token:
        client.new_account(end=end)
    files = client.walk(code, password=password, _end=end)
    target = _select_stream_target(files, file_name)
    _assert_access(target)
    warnings: list[str] = []
    size, expected_md5 = _metadata(target, verify, warnings)
    url = trusted_download_url(target.get("link"))

    headers = {
        "Cookie": f"accountToken={client.token}",
        "Accept-Encoding": "identity",
    }
    md5 = hashlib.md5(usedforsecurity=False)
    sha = hashlib.sha256()
    with client.session() as s:
        r = _follow_redirects(client, s, url, headers, end)
        with r:
            if r.status_code == 429 or r.status_code >= 500:
                raise GofileError(
                    "RATE_LIMIT" if r.status_code == 429 else "NETWORK_ERROR",
                    "Stream download service unavailable",
                    retryable=True,
                    http_status=r.status_code,
                )
            if r.status_code != 200:
                raise GofileError(
                    "ACCESS_DENIED", "Stream download denied", http_status=r.status_code
                )
            written = _stream_to_sink(client, r, sink, size, end, md5, sha)

    if written != size:
        raise GofileError("INTEGRITY_ERROR", f"Truncated stream download ({written}/{size} bytes)")
    if verify and expected_md5 and md5.hexdigest().lower() != expected_md5.lower():
        raise GofileError("INTEGRITY_ERROR", "Stream download MD5 mismatch")

    return {
        "ok": True,
        "file": target.get("name"),
        "size": written,
        "md5": md5.hexdigest(),
        "sha256": sha.hexdigest(),
        "verified": bool(verify and expected_md5),
        "warnings": warnings,
    }
