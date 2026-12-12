"""S3-compatible local gateway over an owned Gofile folder (`gft serve s3`).

Supports `ListBuckets`, `ListObjectsV2`, `HeadObject`, `GetObject` (with `Range`), `PutObject`,
`DeleteObject`, and S3 Multipart Upload (`CreateMultipartUpload`, `UploadPart`,
`CompleteMultipartUpload`, `AbortMultipartUpload`) for Restic, Kopia, Litestream, DVC, and the `aws` CLI with
`--endpoint-url`.
"""

import shutil
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from gofile_tool.filesystem.paths import normalize_code

from .context import _S3Context
from .multipart import _S3MultipartMixin
from .read import _S3ReadMixin
from .write import _S3WriteMixin


class _S3Handler(_S3ReadMixin, _S3WriteMixin, _S3MultipartMixin):
    """The complete S3 request handler: read, write, and multipart verbs."""


class _S3Server(ThreadingHTTPServer):
    """Threading HTTP server that owns the gateway context and removes its spool directory."""

    s3_context: _S3Context

    def server_close(self) -> None:
        """Close the listener and remove the gateway spool directory."""
        super().server_close()
        shutil.rmtree(self.s3_context.spool_root, ignore_errors=True)


def create_s3_gateway(
    client: Any,
    root_folder_id: str,
    *,
    bucket_name: str = "gofile",
    host: str = "127.0.0.1",
    port: int = 0,
    access_key: Optional[str] = None,
    secret_key: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a local S3-compatible gateway mapping `bucket_name` onto `root_folder_id`.

    With `secret_key` set, AWS SigV4 signatures are verified; without it only `Bearer <access_key>`
    is accepted, and an unsigned SigV4 header is never trusted.
    """
    client.require_owner()
    context = _S3Context(
        client=client,
        root_id=normalize_code(root_folder_id),
        bucket=bucket_name,
        access_key=access_key,
        secret_key=secret_key,
        spool_root=Path(tempfile.mkdtemp(prefix="gft-s3-")),
    )
    server = _S3Server((host, port), _S3Handler)
    server.s3_context = context
    return server
