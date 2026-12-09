"""Opt-in download checks in private temporary directories, not a retention guarantee.

Run once manually or from an external scheduler. No accounts, daemon, retention
mutation or automatic schedule are created. Preview performs no network access.
"""

import argparse as argparse
import math as math
import os as os
import shutil as shutil
import tempfile as tempfile
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path as Path
from typing import Any as Any
from typing import Optional as Optional
from typing import Sequence as Sequence

from gofile_tool.cli.extended_commands import read_targets as read_targets
from gofile_tool.cli.extended_commands import selection_options as selection_options
from gofile_tool.cli.output import emit as emit
from gofile_tool.cli.output import output_mode as output_mode
from gofile_tool.cli.units import byte_rate as byte_rate
from gofile_tool.cli.units import byte_size as byte_size
from gofile_tool.cli.units import duration as duration
from gofile_tool.cli.vocabulary import FrontendParser as FrontendParser
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.filesystem.store import SafeStore as SafeStore
from gofile_tool.transfers.limiter import BandwidthLimiter as BandwidthLimiter
from gofile_tool.transfers.limiter import _CancelSignal as _CancelSignal

from .common import MAX_COMBINED_WORKERS as MAX_COMBINED_WORKERS
from .common import MAX_JOBS as MAX_JOBS
from .common import MAX_WORKERS as MAX_WORKERS
from .limiter import _PayloadLimiter as _PayloadLimiter
from .limiter import _RunSignal as _RunSignal
from .parser import _parser as _parser
from .runner import _download_target as _download_target
from .runner import _execute as _execute
from .runner import _validate as _validate
from .runner import main as main
