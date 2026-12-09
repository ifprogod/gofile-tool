"""Declarative, validated backup jobs and automated restore drills.

Job files are JSON (Python 3.9+) or TOML (Python 3.11+, or ``tomli`` when
installed).  A job describes *what* to protect; credentials stay in the
existing token/keyring/environment mechanisms and are never stored in the spec.
"""

from __future__ import annotations

import hashlib as hashlib
import inspect as inspect
import json as json
import os as os
import re as re
import tempfile as tempfile
import time as time
from dataclasses import dataclass as dataclass
from dataclasses import field as field
from pathlib import Path as Path
from typing import Any as Any
from typing import Mapping as Mapping
from typing import Optional as Optional

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import component as component

from .drill import _tree_digest as _tree_digest
from .drill import run_restore_drill as run_restore_drill
from .model import _PROGRAMMATIC_STORAGE_OPTIONS as _PROGRAMMATIC_STORAGE_OPTIONS
from .model import BackupJob as BackupJob
from .model import _optional_str as _optional_str
from .model import _toml_loads as _toml_loads
from .model import load_job_spec as load_job_spec
from .model import parse_job_spec as parse_job_spec
from .naming import _ARCHIVE_SUFFIXES as _ARCHIVE_SUFFIXES
from .naming import _BACKUP_STAMP as _BACKUP_STAMP
from .naming import _BACKUP_STAMP_TAIL as _BACKUP_STAMP_TAIL
from .naming import _INDEX_SUFFIX as _INDEX_SUFFIX
from .naming import _archive_extension as _archive_extension
from .naming import _archive_name as _archive_name
from .naming import _archive_suffix as _archive_suffix
from .naming import _backup_candidates as _backup_candidates
from .naming import _backup_groups as _backup_groups
from .naming import _classify_backup_name as _classify_backup_name
from .naming import _created as _created
from .naming import _group_order as _group_order
from .naming import _next_archive_name as _next_archive_name
from .naming import _recency as _recency
from .naming import _stamp_rank as _stamp_rank
from .storage import _STORAGE_STAMP as _STORAGE_STAMP
from .storage import _close_storage as _close_storage
from .storage import _is_storage_backup as _is_storage_backup
from .storage import _open_storage as _open_storage
from .storage import _plugin_options as _plugin_options
from .storage import _prune_gofile as _prune_gofile
from .storage import _prune_storage as _prune_storage
from .storage import _run_storage_backup as _run_storage_backup
from .storage import _storage_backup_keys as _storage_backup_keys
from .storage import _storage_rank as _storage_rank
from .storage import _versioned_key as _versioned_key
from .storage import run_backup_job as run_backup_job
