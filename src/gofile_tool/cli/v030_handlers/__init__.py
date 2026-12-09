"""CLI execution handlers for v0.3.0 subsystems (`repo`, `serve`, `lifecycle`, `watch`,
`git-lfs`, `pack-inspect`, `archive-extract`, `keygen`, `sign`, `verify-sig`, `tui`).
"""

import contextlib as contextlib
import json as json
import os as os
import sys as sys
import tempfile as tempfile
from argparse import Namespace as Namespace
from pathlib import Path as Path
from typing import Any as Any
from typing import Optional as Optional

from gofile_tool.errors import GofileError as GofileError

from .lifecycle import run_git_lfs_command as run_git_lfs_command
from .lifecycle import run_lifecycle_command as run_lifecycle_command
from .lifecycle import run_watch_command as run_watch_command
from .security import _atomic_write_json as _atomic_write_json
from .security import _env_secret as _env_secret
from .security import run_keygen_command as run_keygen_command
from .security import run_sign_command as run_sign_command
from .security import run_verify_sig_command as run_verify_sig_command
from .serve import run_serve_command as run_serve_command
from .serve import run_tui_command as run_tui_command
from .transfers import run_archive_extract_command as run_archive_extract_command
from .transfers import run_pack_inspect_command as run_pack_inspect_command
from .transfers import run_repo_command as run_repo_command
