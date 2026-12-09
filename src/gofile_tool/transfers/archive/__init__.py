"""Single-stream directory archive upload (`archive-upload`), hardened extraction (`archive-download`),
Zstandard (`.tar.zst`) streaming compression, and O(1) HTTP Range single-member extraction (`.gftidx`).
"""

import contextlib as contextlib
import gzip as gzip
import hashlib as hashlib
import importlib as importlib
import json as json
import lzma as lzma
import os as os
import secrets as secrets
import stat as stat
import tarfile as tarfile
import tempfile as tempfile
import time as time
import zlib as zlib
from pathlib import Path as Path
from pathlib import PurePosixPath as PurePosixPath
from typing import Any as Any
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Union as Union

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import component as component
from gofile_tool.filesystem.paths import printable_name as printable_name
from gofile_tool.filesystem.paths import safe_destination as safe_destination
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.transfers.crypto import ENCRYPTED_SUFFIX as ENCRYPTED_SUFFIX
from gofile_tool.transfers.crypto import decrypt_file as decrypt_file
from gofile_tool.transfers.crypto import encrypt_file as encrypt_file
from gofile_tool.transfers.fetch import FetchState as FetchState
from gofile_tool.transfers.fetch import fetch_with_retries as fetch_with_retries
from gofile_tool.transfers.fetch import transient_status_error as transient_status_error
from gofile_tool.transfers.pack import MANIFEST_SUFFIX as MANIFEST_SUFFIX
from gofile_tool.transfers.pack import _can_stream_directly as _can_stream_directly
from gofile_tool.transfers.pack import _upload_raw_buffer as _upload_raw_buffer
from gofile_tool.transfers.pack import pack_upload as pack_upload
from gofile_tool.transfers.upload_plan import plan_upload as plan_upload

from .build import SUPPORTED_COMPRESSIONS as SUPPORTED_COMPRESSIONS
from .build import _archive_extension as _archive_extension
from .build import _file_digest_and_size as _file_digest_and_size
from .build import _normalize_compression as _normalize_compression
from .build import _write_deterministic_tar_entries as _write_deterministic_tar_entries
from .build import _write_seekable_zstd_from_tar as _write_seekable_zstd_from_tar
from .build import build_deterministic_archive as build_deterministic_archive
from .build import build_deterministic_targz as build_deterministic_targz
from .build import build_tar_index as build_tar_index
from .common import INDEX_SUFFIX as INDEX_SUFFIX
from .common import _zstd_module as _zstd_module
from .download import archive_download as archive_download
from .extract import ZSTD_MAGIC as ZSTD_MAGIC
from .extract import SafeTarExtractor as SafeTarExtractor
from .member import _iter_exact_frames as _iter_exact_frames
from .member import archive_extract_member as archive_extract_member
from .tar_object import _extract_tar_object as _extract_tar_object
from .tar_safety import _DIRFD_SUPPORTED as _DIRFD_SUPPORTED
from .tar_safety import DEFAULT_MAX_MEMBER_BYTES as DEFAULT_MAX_MEMBER_BYTES
from .tar_safety import DEFAULT_MAX_MEMBERS as DEFAULT_MAX_MEMBERS
from .tar_safety import DEFAULT_MAX_TOTAL_BYTES as DEFAULT_MAX_TOTAL_BYTES
from .tar_safety import _safe_extracted_mode as _safe_extracted_mode
from .tar_safety import _safe_tar_member_rel as _safe_tar_member_rel
from .upload import archive_upload as archive_upload

__all__ = [
    "INDEX_SUFFIX",
    "SUPPORTED_COMPRESSIONS",
    "SafeTarExtractor",
    "archive_download",
    "archive_extract_member",
    "archive_upload",
    "build_deterministic_archive",
    "build_deterministic_targz",
    "build_tar_index",
]
