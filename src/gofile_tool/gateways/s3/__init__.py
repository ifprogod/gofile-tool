"""S3-compatible local gateway over an owned Gofile folder (`gft serve s3`).

Supports `ListBuckets`, `ListObjectsV2`, `HeadObject`, `GetObject` (with `Range`), `PutObject`,
`DeleteObject`, and S3 Multipart Upload (`CreateMultipartUpload`, `UploadPart`,
`CompleteMultipartUpload`, `AbortMultipartUpload`) for Restic, Kopia, Litestream, DVC, and the `aws` CLI with
`--endpoint-url`.
"""

from gofile_tool.filesystem.paths import component as component
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.gateways.http_errors import SPOOL_CHUNK_BYTES as SPOOL_CHUNK_BYTES
from gofile_tool.gateways.http_errors import GuardedHandler as GuardedHandler
from gofile_tool.gateways.http_errors import declared_length as declared_length
from gofile_tool.gateways.http_errors import guard as guard
from gofile_tool.gateways.http_errors import spool_body as spool_body
from gofile_tool.gateways.http_ranges import iter_remote_slices as iter_remote_slices
from gofile_tool.gateways.http_ranges import parse_http_range as parse_http_range
from gofile_tool.gateways.xml_codec import extract_xml_tags as extract_xml_tags
from gofile_tool.gateways.xml_codec import xml_esc as xml_esc
from gofile_tool.transfers.pack import _can_stream_directly as _can_stream_directly
from gofile_tool.transfers.pack import _upload_raw_file as _upload_raw_file

from .auth import SIGV4_SCHEME as SIGV4_SCHEME
from .auth import _iso_utc as _iso_utc
from .auth import _verify_sigv4 as _verify_sigv4
from .gateway import create_s3_gateway as create_s3_gateway
from .objects import _ensure_s3_folder_chain as _ensure_s3_folder_chain
from .objects import _file_md5 as _file_md5
from .objects import _find_s3_key as _find_s3_key
from .write import MAX_S3_OBJECT_BYTES as MAX_S3_OBJECT_BYTES
