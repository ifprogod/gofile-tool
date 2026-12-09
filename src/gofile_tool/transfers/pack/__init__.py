"""Zero-temp-disk chunked split-upload (`pack-upload`), direct-offset `pwrite` unpack (`pack-download`),
Reed-Solomon erasure parity healing, single-pass Merkle hashing, Ed25519 manifest signing, and
multi-account RAID-0 shard striping (`gftpack` v1 & v2).
"""

import hashlib as hashlib
import io as io
import json as json
import os as os
import shutil as shutil
import tempfile as tempfile
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path as Path
from typing import Any as Any
from typing import Callable as Callable
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Sequence as Sequence
from typing import Union as Union
from typing import cast as cast

import requests as requests
from requests_toolbelt.multipart.encoder import MultipartEncoder as MultipartEncoder

from gofile_tool.api.transport import decode_response as decode_response
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import component as component
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.source import identity as identity
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.source import unchanged as unchanged
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.transfers.aimd import gated as gated
from gofile_tool.transfers.aimd import transfer_window as transfer_window
from gofile_tool.transfers.erasure import MAX_DATA_SHARDS as MAX_DATA_SHARDS
from gofile_tool.transfers.erasure import MAX_PARITY_SHARDS as MAX_PARITY_SHARDS
from gofile_tool.transfers.erasure import rs_encode as rs_encode
from gofile_tool.transfers.erasure import rs_reconstruct as rs_reconstruct
from gofile_tool.transfers.fetch import FetchState as FetchState
from gofile_tool.transfers.fetch import fetch_with_retries as fetch_with_retries
from gofile_tool.transfers.fetch import transient_status_error as transient_status_error
from gofile_tool.transfers.signing import SIGNATURE_FIELD as SIGNATURE_FIELD
from gofile_tool.transfers.signing import sign_manifest as sign_manifest
from gofile_tool.transfers.signing import verify_manifest as verify_manifest
from gofile_tool.transfers.upload import UPLOAD_URL as UPLOAD_URL
from gofile_tool.transfers.upload import UploadMixin as UploadMixin
from gofile_tool.transfers.upload import _validated_upload_response as _validated_upload_response
from gofile_tool.transfers.upload_regions import REGIONAL_UPLOAD_URLS as REGIONAL_UPLOAD_URLS
from gofile_tool.transfers.upload_regions import probe_fastest_region as probe_fastest_region

from .common import MANIFEST_SUFFIX as MANIFEST_SUFFIX
from .direct import _direct_pwrite_unpack as _direct_pwrite_unpack
from .download import _stage_pack_parts as _stage_pack_parts
from .download import _staged_part_matches as _staged_part_matches
from .download import pack_download as pack_download
from .inspect import _can_direct_unpack as _can_direct_unpack
from .inspect import _fetch_remote_bytes as _fetch_remote_bytes
from .inspect import _index_remote_pack_files as _index_remote_pack_files
from .inspect import pack_inspect as pack_inspect
from .limits import DEFAULT_CHUNK_BYTES as DEFAULT_CHUNK_BYTES
from .limits import MAX_PACK_WORKERS as MAX_PACK_WORKERS
from .limits import MIN_CHUNK_BYTES as MIN_CHUNK_BYTES
from .manifest import _is_count as _is_count
from .manifest import _load_manifest as _load_manifest
from .manifest import _manifest_error as _manifest_error
from .manifest import _optional_str as _optional_str
from .manifest import _validate_manifest_schema as _validate_manifest_schema
from .send import _prepare_shard_targets as _prepare_shard_targets
from .send import pack_upload as pack_upload
from .transport import _can_stream_directly as _can_stream_directly
from .transport import _merkle_root as _merkle_root
from .transport import _resolve_upload_url as _resolve_upload_url
from .transport import _SliceStream as _SliceStream
from .transport import _upload_bytes_zero_disk as _upload_bytes_zero_disk
from .transport import _upload_raw_buffer as _upload_raw_buffer
from .transport import _upload_raw_file as _upload_raw_file
from .transport import _upload_slice_zero_disk as _upload_slice_zero_disk
