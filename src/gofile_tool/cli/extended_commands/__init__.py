"""Provide composable handlers for batch, sync, pack, crypto, reconcile, and management commands."""

import hashlib as hashlib
import json as json
import os as os
import sys as sys
from argparse import Namespace as Namespace
from importlib.resources import files as files
from pathlib import Path as Path
from typing import Any as Any
from typing import Optional as Optional
from typing import Protocol as Protocol
from typing import TextIO as TextIO
from typing import TypedDict as TypedDict
from typing import Union as Union
from typing import cast as cast

from gofile_tool.api.management import OPERATIONS as OPERATIONS
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.store import clean_idle_locks as clean_idle_locks
from gofile_tool.transfers.planning import select_files as select_files

from .dispatch import execute_extended as execute_extended
from .handlers import _download_batch as _download_batch
from .handlers import _list_contents as _list_contents
from .handlers import _manage_content as _manage_content
from .handlers import _optional_passphrase as _optional_passphrase
from .handlers import _run_crypto as _run_crypto
from .handlers import _run_sync as _run_sync
from .handlers import _verify_file as _verify_file
from .schema import COMMANDS as COMMANDS
from .schema import MAX_BATCH_TARGETS as MAX_BATCH_TARGETS
from .schema import NO_TARGET as NO_TARGET
from .schema import _ExtendedClient as _ExtendedClient
from .schema import _load_schema as _load_schema
from .schema import _read_lines as _read_lines
from .schema import _Selection as _Selection
from .schema import read_targets as read_targets
from .schema import selection_options as selection_options
