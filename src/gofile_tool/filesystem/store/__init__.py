"""Anchored filesystem operations and per-destination process locks.

POSIX directory descriptors prevent path-prefix swaps from redirecting I/O.
Leaf descriptors reject symlinks, non-regular files and hardlinks before truncation.
On Windows the private-directory policy and lstat checks are a weaker fallback;
it is NOT represented as POSIX-equivalent protection against local path races.
"""

import contextlib as contextlib
import errno as errno
import hashlib as hashlib
import json as json
import os as os
import stat as stat
import tempfile as tempfile
import uuid as uuid
from pathlib import Path as Path
from typing import IO as IO
from typing import Any as Any
from typing import BinaryIO as BinaryIO
from typing import Literal as Literal
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Union as Union
from typing import overload as overload

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.locks import lock_file as lock_file
from gofile_tool.filesystem.paths import safe_destination as safe_destination

from .locks import ANCHORED as ANCHORED
from .locks import _open_runtime_lock as _open_runtime_lock
from .locks import _runtime_lock_dir_fd as _runtime_lock_dir_fd
from .locks import clean_idle_locks as clean_idle_locks
from .store import SafeStore as SafeStore
from .store import _close_failed_setup as _close_failed_setup
from .store import _validate_mode as _validate_mode
