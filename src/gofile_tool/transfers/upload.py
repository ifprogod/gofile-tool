"""Streaming uploads; a mutation is replayed only when it provably did not commit.

A retryable rejection from the service (HTTP 429/5xx) or a connect-phase timeout means
no file was stored, so the request may be replayed within the `--retries` budget. An
ambiguous failure after bytes were sent (read timeout, reset, truncated body) is never
replayed automatically.
"""

import os
import secrets
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional, Protocol, Union, cast

import requests

from gofile_tool import telemetry
from gofile_tool.api.contents.options import MAX_PAGES
from gofile_tool.api.transport import decode_response
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.filesystem.source import hashes, identity, open_source, unchanged
from gofile_tool.transfers.upload_regions import REGIONAL_UPLOAD_URLS, probe_fastest_region
from gofile_tool.transfers.upload_stream import GuardedEncoder, _UploadStreamClient

UPLOAD_URL = "https://upload.gofile.io/uploadfile"


class _UploadClient(_UploadStreamClient, Protocol):
    deadline: float
    retries: int
    token: Optional[str]
    upload_region: str

    def session(self) -> Any:
        """Return the session used for upload requests."""
        ...

    def pause(self, attempt: int, end: float, retry_after: Optional[str] = None) -> None:
        """Wait before the next attempt, honoring `Retry-After` and the deadline."""
        ...

    def new_account(self, *, end: Optional[float] = None) -> bool:
        """Create a guest account and store its token."""
        ...

    def set_public(
        self,
        content_id: Optional[str] = None,
        code: Optional[str] = None,
        parent_id: Optional[str] = None,
    ) -> bool:
        """Publish owned content or make it private again."""
        ...

    def request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        """Send one API request and return the decoded payload."""
        ...

    def info(
        self,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        *,
        _end: Optional[float] = None,
    ) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...

    def delete(self, *ids: Any) -> dict[str, Any]:
        """Delete the given content ids (owner token required)."""
        ...


def _same_name_file_ids(client: Any, folder_id: str, name: str, end: float) -> list[str]:
    """Return ids of every top-level file in `folder_id` named exactly `name`.

    Gofile keeps same-name uploads as separate records, so `--replace` must find
    all of them. Pages are `page_size=100`; a short page ends the scan.
    """
    matches: list[str] = []
    seen: set[str] = set()
    page = 1
    while page <= MAX_PAGES:
        j = client.info(folder_id, page=page, page_size=100, _end=end)
        data = j.get("data")  # info() already rejects non-dict/non-folder payloads
        if data.get("type") != "folder":
            raise GofileError("INVALID_INPUT", "--replace target must be a folder")
        children = data.get("children", {})
        if not isinstance(children, dict):
            raise GofileError("SCHEMA_ERROR", "Expected children mapping")
        fresh = 0
        for child in children.values():
            if (
                not isinstance(child, dict)
                or not isinstance(child.get("id"), str)
                or not child["id"]
            ):
                raise GofileError("SCHEMA_ERROR", "Child has no ID")
            if child["id"] in seen:
                continue
            seen.add(child["id"])
            fresh += 1
            if child.get("type") == "file" and child.get("name") == name:
                matches.append(child["id"])
        if len(children) < 100:
            return matches
        if fresh == 0:
            raise GofileError("SCHEMA_ERROR", "Pagination made no progress")
        page += 1
    raise GofileError("SCHEMA_ERROR", "Pagination safety limit exceeded")


def _telemetry_bytes(raw: Any) -> int:
    """Coerce an untrusted server `size` for telemetry; never raises.

    A malformed value (dict, NaN, negative) must not crash the upload path with
    TypeError/ValueError before `_verified_upload_metadata` can report its
    structured INTEGRITY_ERROR for the same response.
    """
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw >= 0:
        return int(raw)
    return 0


def _validated_upload_response(
    j: dict[str, Any],
) -> tuple[dict[str, Any], Optional[str], Optional[str]]:
    d = j.get("data")
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not d["id"].strip():
        raise GofileError(
            "SCHEMA_ERROR", "Upload response has invalid content ID; remote file may exist"
        )
    page, code = d.get("downloadPage"), d.get("code")
    if (page is not None and not isinstance(page, str)) or (
        code is not None and not isinstance(code, str)
    ):
        raise GofileError(
            "SCHEMA_ERROR", "Upload response has invalid link metadata; remote file may exist"
        )
    return d, page, code


def _verified_upload_metadata(
    d: dict[str, Any], snapshot: Mapping[str, int], digest: Mapping[str, str]
) -> bool:
    remote_size = d.get("size")
    if remote_size is not None and (
        not isinstance(remote_size, int)
        or isinstance(remote_size, bool)
        or remote_size != snapshot["size"]
    ):
        raise GofileError(
            "INTEGRITY_ERROR", "Uploaded metadata does not match source; remote file may exist"
        )
    remote_md5 = d.get("md5")
    if remote_md5 is not None and not isinstance(remote_md5, str):
        raise GofileError(
            "INTEGRITY_ERROR", "Uploaded metadata does not match source; remote file may exist"
        )
    verified = (
        remote_size is not None
        and isinstance(remote_md5, str)
        and remote_md5.lower() == digest["md5"]
    )
    if remote_md5 and not verified:
        raise GofileError(
            "INTEGRITY_ERROR", "Uploaded metadata does not match source; remote file may exist"
        )
    return verified


def _resolve_self_upload_target(client: Any, end: float) -> str:
    """Resolve the upload endpoint for this client's region policy (with caching)."""
    if client.upload_region == "auto":
        return UPLOAD_URL
    if client.upload_region == "fastest":
        cached_url = getattr(client, "_resolved_upload_url", None)
        if not isinstance(cached_url, str) or not cached_url:
            _, cached_url = probe_fastest_region(
                client.session, timeout=min(4.0, client.remaining(end))
            )
            client._resolved_upload_url = cached_url
        return cached_url
    return REGIONAL_UPLOAD_URLS[client.upload_region]


def _apply_public_and_link(
    client: Any,
    result: dict[str, Any],
    d: dict[str, Any],
    page: Any,
    code: Any,
    public: bool,
) -> None:
    """Set the public flag (best effort) and attach a share link when available."""
    if public:
        try:
            client.set_public(d["id"], parent_id=d.get("parentFolder"))
            result["public"] = True
        except GofileError as e:
            result.update(ok=False, error=e.as_dict())
    # Construct a share URL only when the API supplies a usable identifier.
    if page:
        result["link"] = page
    elif code:
        result["link"] = "https://gofile.io/d/" + code


@contextmanager
def _upload_session(path: Union[str, os.PathLike[str]]) -> Iterator[None]:
    """Track live upload bytes in telemetry for the TUI panel and MCP progress readers.

    Every exit path ends the session so a failed upload never leaves a stale marker.
    """
    telemetry.begin_session("upload", Path(path).stat().st_size)
    try:
        yield
    finally:
        telemetry.end_session()


class UploadMixin:
    """Upload one file with hashing, verification, and region selection."""

    def upload(
        self: _UploadClient,
        path: Union[str, os.PathLike[str]],
        folder_id: Optional[str] = None,
        public: bool = False,
        timeout: Optional[float] = None,
        *,
        _end: Optional[float] = None,
        expected: Optional[Mapping[str, int]] = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        """Upload one local file and verify its size and MD5 against the pre-upload digest.

        With `replace`, a same-name file already in `folder_id` is swapped safely: the new
        bytes upload under a temporary name, verify against the local digest, and only then
        are the old records deleted and the new one renamed to the original name — so a
        failed upload or verification can never destroy the previous copy.
        """
        if not path or not Path(path).is_file():
            raise GofileError("INVALID_INPUT", "Upload source must be a file")
        started = time.monotonic()
        end = _end if _end is not None else time.monotonic() + (timeout or self.deadline)
        original_name = Path(path).name
        remote_name = original_name
        replaced_ids: list[str] = []
        if replace:
            if not folder_id:
                raise GofileError(
                    "INVALID_INPUT",
                    "--replace requires --folder-id (the folder holding the file to replace)",
                )
            if not self.token:
                raise GofileError(
                    "AUTH_REQUIRED",
                    "--replace requires an owner token; guest uploads cannot replace existing files",
                )
            replaced_ids = _same_name_file_ids(self, normalize_code(folder_id), original_name, end)
            if replaced_ids:
                remote_name = f"{original_name}.gftrep-{secrets.token_hex(4)}"
        fields: dict[str, Any] = {}
        if folder_id:
            fields["folderId"] = normalize_code(folder_id)
        with _upload_session(path), open_source(path) as fh, self.session() as s:
            snapshot = identity(fh)
            if expected is not None and snapshot != expected:
                raise GofileError("INTEGRITY_ERROR", "Source no longer matches upload plan")
            digest = hashes(fh, end, self.remaining)
            unchanged(fh, snapshot)
            if not self.token:
                self.new_account(end=end)
            fields["token"] = self.token
            fields["file"] = (remote_name, fh, "application/octet-stream")
            encoder = GuardedEncoder(fields, fh, snapshot, self, end)
            target_url = _resolve_self_upload_target(self, end)
            # Account creation supplies a token; the cast is static only.
            attempt = 0
            while True:
                retry_after = None
                try:
                    with s.post(
                        target_url,
                        data=encoder,
                        headers={
                            "Content-Type": encoder.content_type,
                            "Authorization": "Bearer " + cast(str, self.token),
                        },
                        timeout=self.remaining(end),
                        allow_redirects=False,
                    ) as r:
                        retry_after = r.headers.get("Retry-After")
                        j = decode_response(r)
                    break
                except requests.ConnectTimeout:
                    # The connection was never established, so nothing was sent.
                    error = GofileError(
                        "NETWORK_ERROR",
                        "Upload connection timed out before any data was sent",
                        retryable=True,
                    )
                except requests.RequestException:
                    raise GofileError(
                        "NETWORK_ERROR",
                        "Upload failed; completion is unknown. No automatic replay was attempted.",
                    ) from None
                except GofileError as e:
                    if not e.retryable:
                        raise
                    error = e
                if attempt >= self.retries:
                    raise GofileError(
                        error.code,
                        f"{error} (upload gave up after {attempt + 1} attempt(s))",
                        retryable=error.retryable,
                        http_status=error.http_status,
                        api_status=error.api_status,
                    ) from None
                self.pause(attempt, end, retry_after)
                attempt += 1
                fh.seek(0)
                encoder = GuardedEncoder(fields, fh, snapshot, self, end)
            # `unchanged` compares device, inode, size, mtime, and ctime with the pre-upload
            # snapshot; any write moves ctime, so re-hashing would only repeat work the identity
            # check already covers.
            unchanged(fh, snapshot)
        d, page, code = _validated_upload_response(j)
        telemetry.append_event(
            "upload",
            bytes=_telemetry_bytes(d.get("size")),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        verified = _verified_upload_metadata(d, snapshot, digest)
        result: dict[str, Any] = {
            "sha256": digest["sha256"],
            "verified_remote": verified,
            "ok": True,
            "file_id": d["id"],
            "folder_id": (
                d.get("parentFolder")
                if isinstance(d.get("parentFolder"), str) and d.get("parentFolder")
                else None
            ),
            "name": d.get("name"),
            "size": d.get("size"),
            "md5": d.get("md5"),
            "page": d.get("downloadPage"),
            "public": None,
            "public_requested": public,
        }
        if replaced_ids:
            new_id = cast(str, d["id"])
            if not verified:
                cleanup_note = ""
                try:
                    self.delete(new_id)
                except GofileError as cleanup:
                    cleanup_note = (
                        f"; the unverified temp upload {new_id} could not be removed "
                        f"({cleanup.code}) and must be deleted manually"
                    )
                raise GofileError(
                    "INTEGRITY_ERROR",
                    f"replace aborted: uploaded bytes failed verification; the previous "
                    f"{original_name!r} was kept{cleanup_note}",
                )
            try:
                self.delete(*replaced_ids)
            except GofileError as err:
                raise GofileError(
                    err.code,
                    f"replace incomplete: the new bytes are stored as {remote_name!r} "
                    f"({new_id}); the previous copy may still exist — verify both before "
                    f"retrying",
                ) from err
            try:
                self.request(
                    "PUT",
                    f"/contents/{new_id}/update",
                    json={
                        "attribute": "name",
                        "attributeValue": original_name,
                        "recursive": False,
                    },
                    end=end,
                    website=True,
                )
            except GofileError as err:
                raise GofileError(
                    err.code,
                    f"replace incomplete: the previous copy was deleted and the new file "
                    f"is stored as {remote_name!r} ({new_id}) — rename it to "
                    f"{original_name!r}",
                ) from err
            result["replaced"] = len(replaced_ids)
            result["name"] = original_name
        _apply_public_and_link(self, result, d, page, code, public)
        return result
