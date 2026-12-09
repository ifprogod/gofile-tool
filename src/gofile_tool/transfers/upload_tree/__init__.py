"""DAG-capable directory upload executor with durable JSON/SQLite-WAL mutation ledgers.

Supports sequential (`workers=1`) and concurrent (`workers=2..256`) execution while
maintaining non-replay guarantees via per-mutation `inflight` tracking and optional
pre-resume remote reconciliation (`reconcile=True`).
"""

import hashlib as hashlib
import json as json
import os as os
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path as Path
from typing import Any as Any
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Protocol as Protocol
from typing import Union as Union
from typing import cast as cast

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.source import hashes as hashes
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.source import unchanged as unchanged
from gofile_tool.jobs.journal import SQLiteJournal as SQLiteJournal
from gofile_tool.jobs.journal import open_journal as open_journal
from gofile_tool.transfers.aimd import gated as gated
from gofile_tool.transfers.aimd import transfer_window as transfer_window
from gofile_tool.transfers.upload_plan import plan_upload as plan_upload

from .common import _JobRun as _JobRun
from .common import _UploadTreeClient as _UploadTreeClient
from .job import MAX_UPLOAD_WORKERS as MAX_UPLOAD_WORKERS
from .job import upload_tree as upload_tree
from .ledger import JSON_CHECKPOINT_INTERVAL as JSON_CHECKPOINT_INTERVAL
from .ledger import _checkpoint as _checkpoint
from .ledger import _create_folder_remote as _create_folder_remote
from .ledger import _validate_history as _validate_history
from .ledger import _verify_completed as _verify_completed
from .parallel import run_parallel as run_parallel
from .prepare import MAX_DURABLE_FILES as MAX_DURABLE_FILES
from .prepare import _PreparedJob as _PreparedJob
from .prepare import prepare_job as prepare_job
from .sequential import run_sequential as run_sequential
from .state import load_state as load_state
