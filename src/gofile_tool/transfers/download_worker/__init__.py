"""One-file transfer: retries, ranges, segmented bitmap checkpoints, and atomic publication."""

import hashlib as hashlib
import json as json
import os as os
import re as re
import sys as sys
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from typing import Any as Any
from typing import Callable as Callable
from typing import Optional as Optional
from typing import Protocol as Protocol
from typing import Union as Union
from typing import cast as cast

import requests as requests

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import safe_destination as safe_destination
from gofile_tool.filesystem.paths import trusted_download_url as trusted_download_url
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.i18n import translate as translate
from gofile_tool.transfers.aimd import gated as gated
from gofile_tool.transfers.aimd import transfer_window as transfer_window
from gofile_tool.transfers.limiter import BandwidthLimiter as BandwidthLimiter
from gofile_tool.transfers.limiter import _CancelSignal as _CancelSignal

from .common import MAX_SEGMENTS as MAX_SEGMENTS
from .common import SEGMENT_BITMAP_SUFFIX as SEGMENT_BITMAP_SUFFIX
from .http import _assert_access as _assert_access
from .http import _download_status_complete as _download_status_complete
from .http import _DownloadClient as _DownloadClient
from .http import _follow_redirects as _follow_redirects
from .http import _metadata as _metadata
from .http import _response_range as _response_range
from .http import _write_chunks as _write_chunks
from .segmented import MIN_SEGMENT_SIZE as MIN_SEGMENT_SIZE
from .segmented import _load_verified_bitmap as _load_verified_bitmap
from .segmented import _save_bitmap as _save_bitmap
from .segmented import _transfer_segmented as _transfer_segmented
from .transfer import _prepare_partial as _prepare_partial
from .transfer import transfer_one as transfer_one
