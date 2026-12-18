"""S3-compatible storage plugin (AWS S3, MinIO, Cloudflare R2, Ceph)."""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import Any, Callable

from gofile_tool.errors import GofileError
from gofile_tool.storage.base import (
    atomic_publish,
    clean_key,
    regular_source,
    sha256_file,
    temporary_sibling,
)

_MISSING_CODES = frozenset({"NoSuchKey", "NoSuchBucket", "NotFound", "404"})
_DENIED_CODES = frozenset({"AccessDenied", "Forbidden", "403", "AllAccessDisabled"})
_THROTTLED_CODES = frozenset(
    {"SlowDown", "Throttling", "ThrottlingException", "RequestLimitExceeded"}
)


def _s3_error(exc: Exception, what: str) -> GofileError:
    """Map a boto3/botocore failure to a structured error without assuming `NOT_FOUND`.

    Only an explicit missing-object response means "not found"; a refused request, a throttled one,
    or a dropped connection is not a missing object.
    """
    response = getattr(exc, "response", None)
    if not isinstance(response, Mapping):
        # Connection, endpoint and credential failures carry no service response.
        return GofileError("NETWORK_ERROR", f"S3 {what} failed", retryable=True)
    error = response.get("Error")
    code = str(error.get("Code", "")) if isinstance(error, Mapping) else ""
    metadata = response.get("ResponseMetadata")
    raw_status = metadata.get("HTTPStatusCode") if isinstance(metadata, Mapping) else None
    status = (
        raw_status if isinstance(raw_status, int) and not isinstance(raw_status, bool) else None
    )
    if code in _MISSING_CODES or status in (404, 410):
        return GofileError("NOT_FOUND", f"S3 {what} not found", http_status=status)
    if code in _DENIED_CODES or status in (401, 403):
        return GofileError("ACCESS_DENIED", f"S3 {what} denied", http_status=status)
    if status == 429 or code in _THROTTLED_CODES:
        return GofileError("RATE_LIMIT", f"S3 {what} throttled", retryable=True, http_status=status)
    detail = f" with HTTP {status}" if status is not None else ""
    return GofileError(
        "NETWORK_ERROR",
        f"S3 {what} failed{detail}",
        retryable=status is None or status >= 500,
        http_status=status,
    )


class S3Storage:
    """Storage plugin for one S3 bucket and optional key prefix."""

    name = "s3"

    def __init__(
        self,
        bucket: str,
        *,
        prefix: str = "",
        client: Any | None = None,
        region: str | None = None,
    ) -> None:
        if not bucket:
            raise GofileError("INVALID_INPUT", "S3 bucket is required")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        if client is None:
            try:
                boto3 = importlib.import_module("boto3")
            except ImportError:
                raise GofileError(
                    "INVALID_INPUT", "S3 storage requires `pip install boto3`"
                ) from None
            client = boto3.client("s3", region_name=region)
        self.client = client

    def _key(self, key: str) -> str:
        normalized = clean_key(key)
        return f"{self.prefix}/{normalized}" if self.prefix else normalized

    @staticmethod
    def _call(action: str, operation: Callable[[], Any]) -> Any:
        try:
            return operation()
        except GofileError:
            raise
        except Exception as exc:
            raise GofileError("NETWORK_ERROR", f"S3 {action} failed") from exc

    def upload(self, source: Path, key: str) -> dict[str, Any]:
        """Upload `source` as object `key` and return its metadata."""
        src = regular_source(source)
        object_key = self._key(key)
        uploader = getattr(self.client, "upload_file", None)
        if callable(uploader):
            # boto3's managed transfer streams the file and uses multipart for large objects.
            self._call("upload", lambda: uploader(str(src), self.bucket, object_key))
        else:
            # Minimal S3-compatible clients: stream the descriptor instead of buffering it.
            with open(src, "rb") as stream:
                self._call(
                    "upload",
                    lambda: self.client.put_object(Bucket=self.bucket, Key=object_key, Body=stream),
                )
        return {
            "ok": True,
            "bucket": self.bucket,
            "key": object_key,
            "size": src.stat().st_size,
            "sha256": sha256_file(src),
        }

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        """Download object `key` to `destination` through a temporary file."""
        object_key = self._key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=object_key)
        except GofileError:
            raise
        except Exception as exc:
            raise _s3_error(exc, f"object {object_key}") from exc
        body = response["Body"]
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = temporary_sibling(target)
        try:
            with open(temporary, "xb") as stream:
                while True:
                    chunk = body.read(1 << 20)
                    if not chunk:
                        break
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            atomic_publish(temporary, target, overwrite=True)
        finally:
            temporary.unlink(missing_ok=True)
            close = getattr(body, "close", None)
            if callable(close):
                close()
        return {
            "ok": True,
            "bucket": self.bucket,
            "key": object_key,
            "path": str(target),
            "sha256": sha256_file(target),
        }

    def list(self, prefix: str = "") -> list[str]:
        """Return every object key below `prefix`, recursively, as full keys.

        S3 `Prefix` is a string prefix, so `nightly` also matches `nightly2/...` and retention
        pruning would delete another job's backups.
        """
        base = self._key(prefix) if prefix else (f"{self.prefix}/" if self.prefix else "")
        # A collection prefix already ends in "/"; a bare key needs an explicit boundary.
        boundary = "" if not base or base.endswith("/") else f"{base}/"
        found: list[str] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": base}
            if token:
                kwargs["ContinuationToken"] = token
            response = self._call("list", partial(self.client.list_objects_v2, **kwargs))
            for item in response.get("Contents", []):
                key = str(item["Key"])
                if key.endswith("/"):
                    continue  # directory placeholder, not an object
                if boundary and key != base and not key.startswith(boundary):
                    continue
                found.append(
                    key[len(self.prefix) + 1 :]
                    if self.prefix and key.startswith(self.prefix + "/")
                    else key
                )
            if not response.get("IsTruncated"):
                break
            token = response.get("NextContinuationToken")
            if not token:
                break
        return sorted(found)

    def delete(self, key: str) -> None:
        """Delete object `key`."""
        object_key = self._key(key)
        self._call("delete", lambda: self.client.delete_object(Bucket=self.bucket, Key=object_key))

    def exists(self, key: str) -> bool:
        """Report whether object `key` exists; a missing object is not an error."""
        object_key = self._key(key)
        try:
            self.client.head_object(Bucket=self.bucket, Key=object_key)
        except GofileError:
            raise
        except Exception as exc:
            error = _s3_error(exc, f"object {object_key}")
            if error.code == "NOT_FOUND":
                return False
            raise error from exc
        return True
