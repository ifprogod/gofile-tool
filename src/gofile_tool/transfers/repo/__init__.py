"""Content-Defined Chunking (`FastCDC`) deduplicated & encrypted backup repository (`gft repo`).

Implements Gear-hash variable-size Content-Defined Chunking (`FastCDC`), content-addressed
chunk storage (`objects/<sha256>.blk`), optional `GFTENC` encryption of both chunks and
snapshot metadata, immutable point-in-time snapshots (`snapshots/<id>.snap.json`),
bit-verified restore, and orphan garbage collection.
"""

import hashlib as hashlib
import io as io
import json as json
import os as os
import secrets as secrets
import tempfile as tempfile
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path as Path
from typing import Any as Any
from typing import BinaryIO as BinaryIO
from typing import Iterator as Iterator
from typing import Optional as Optional
from typing import Union as Union

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import NameGuard as NameGuard
from gofile_tool.filesystem.paths import component as component
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.paths import safe_destination as safe_destination
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.transfers.aimd import gated as gated
from gofile_tool.transfers.aimd import transfer_window as transfer_window
from gofile_tool.transfers.crypto import MAGIC as MAGIC
from gofile_tool.transfers.crypto import MAGIC_V2 as MAGIC_V2
from gofile_tool.transfers.crypto import decrypt_stream as decrypt_stream
from gofile_tool.transfers.crypto import encrypt_stream as encrypt_stream
from gofile_tool.transfers.pack import _can_stream_directly as _can_stream_directly
from gofile_tool.transfers.pack import _upload_raw_buffer as _upload_raw_buffer
from gofile_tool.transfers.signing import SIGNATURE_FIELD as SIGNATURE_FIELD
from gofile_tool.transfers.signing import sign_manifest as sign_manifest
from gofile_tool.transfers.signing import verify_manifest as verify_manifest
from gofile_tool.transfers.upload_plan import plan_upload as plan_upload

from .backup import repo_backup as repo_backup
from .backup import repo_init as repo_init
from .check import repo_check as repo_check
from .common import CHUNK_SUFFIX as CHUNK_SUFFIX
from .common import DEFAULT_AVG_CHUNK as DEFAULT_AVG_CHUNK
from .common import DEFAULT_MAX_CHUNK as DEFAULT_MAX_CHUNK
from .common import DEFAULT_MIN_CHUNK as DEFAULT_MIN_CHUNK
from .common import MAX_REPO_WORKERS as MAX_REPO_WORKERS
from .common import OBJECTS_DIR_NAME as OBJECTS_DIR_NAME
from .common import REPO_CONFIG_NAME as REPO_CONFIG_NAME
from .common import SNAPSHOT_SUFFIX as SNAPSHOT_SUFFIX
from .common import SNAPSHOTS_DIR_NAME as SNAPSHOTS_DIR_NAME
from .common import _open_or_verify_repo as _open_or_verify_repo
from .fastcdc import _GEAR_TABLE as _GEAR_TABLE
from .fastcdc import _mask_for_bits as _mask_for_bits
from .fastcdc import fastcdc_chunks as fastcdc_chunks
from .objects import _list_folder_all as _list_folder_all
from .objects import _read_remote_bytes as _read_remote_bytes
from .restore import repo_restore as repo_restore
from .snapshots import _decode_snapshot_doc as _decode_snapshot_doc
from .snapshots import _encode_snapshot_doc as _encode_snapshot_doc
from .snapshots import _require_passphrase_for_encrypted as _require_passphrase_for_encrypted
from .snapshots import repo_snapshots as repo_snapshots
