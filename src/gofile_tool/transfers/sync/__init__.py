"""Incremental synchronization (`push`, `pull`, `--mirror`, and `--bidirectional`).

Uses parallel BFS remote tree indexing (`index_workers`), multi-core local hashing,
and optional persistent SQLite WAL `LocalHashCache` (`hash_cache`) so unchanged
multi-terabyte trees synchronize in milliseconds with zero payload disk reads.

A push keeps one remote object per local path: a changed file is uploaded again
and the superseded object is removed afterwards. A pull that meets several remote
objects with one path downloads the newest and reports the older ones.
"""

import hashlib as hashlib
import os as os
import threading as threading
import time as time
import unicodedata as unicodedata
from concurrent.futures import Future as Future
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path as Path
from pathlib import PurePosixPath as PurePosixPath
from typing import Any as Any
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Sequence as Sequence
from typing import Union as Union

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import NameGuard as NameGuard
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.paths import safe_destination as safe_destination
from gofile_tool.filesystem.source import hashes as hashes
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.transfers.aimd import gated as gated
from gofile_tool.transfers.aimd import transfer_window as transfer_window
from gofile_tool.transfers.hash_cache import LocalHashCache as LocalHashCache
from gofile_tool.transfers.upload_plan import plan_upload as plan_upload

from .common import MAX_SYNC_PUSH_WORKERS as MAX_SYNC_PUSH_WORKERS
from .pull import MAX_SYNC_PULL_WORKERS as MAX_SYNC_PULL_WORKERS
from .pull import sync_bidirectional as sync_bidirectional
from .pull import sync_pull as sync_pull
from .push import _parallel_local_hashes as _parallel_local_hashes
from .push import sync_push as sync_push
from .tree import _DUPLICATE_WARNING_LIMIT as _DUPLICATE_WARNING_LIMIT
from .tree import _SYNC_TEMP_SUFFIXES as _SYNC_TEMP_SUFFIXES
from .tree import MAX_SYNC_PAGES as MAX_SYNC_PAGES
from .tree import _create_time as _create_time
from .tree import _fold_path as _fold_path
from .tree import _index_remote_tree as _index_remote_tree
from .tree import _reject_colliding_destinations as _reject_colliding_destinations
from .tree import _resolve_duplicate_destinations as _resolve_duplicate_destinations
