"""Opt-in local download jobs. No daemon, stored credentials or remote mutations.

Run with python -m gofile_tool.jobs.download_queue --help. Existing gft contracts
and the upload ledger are unchanged. Cancellation is cooperative, not a syscall kill.
"""

import argparse as argparse
import hashlib as hashlib
import json as json
import os as os
import re as re
import uuid as uuid
from pathlib import Path as Path
from typing import Any as Any
from typing import NoReturn as NoReturn
from typing import Optional as Optional
from typing import Protocol as Protocol
from typing import Sequence as Sequence
from typing import Union as Union

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.jobs.journal import MAX_JOURNAL as MAX_JOURNAL
from gofile_tool.jobs.journal import Journal as Journal
from gofile_tool.transfers.limiter import _CancelSignal as _CancelSignal
from gofile_tool.transfers.planning import select_files as select_files

from .cli import _QueueParser as _QueueParser
from .cli import main as main
from .cli import queue_parser as queue_parser
from .execute import _execute_job as _execute_job
from .model import _BINDING as _BINDING
from .model import _ID as _ID
from .model import _STATES as _STATES
from .model import MAX_DRAIN_JOBS as MAX_DRAIN_JOBS
from .model import MAX_QUEUE_JOBS as MAX_QUEUE_JOBS
from .model import MAX_QUEUE_WORKERS as MAX_QUEUE_WORKERS
from .model import _Cancellation as _Cancellation
from .model import _Client as _Client
from .model import _JobClientView as _JobClientView
from .model import _valid_binding as _valid_binding
from .model import _validate as _validate
from .model import _validate_identity as _validate_identity
from .model import _validate_jobs as _validate_jobs
from .model import _validate_options as _validate_options
from .queue import DownloadQueue as DownloadQueue
from .queue import _publish_job as _publish_job
