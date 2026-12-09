"""Bounded atomic JSON & SQLite-WAL job journals, protected by SafeStore process locks."""

import contextlib as contextlib
import json as json
import os as os
import sqlite3 as sqlite3
from pathlib import Path as Path
from typing import Any as Any
from typing import Iterator as Iterator
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Union as Union
from urllib.parse import quote as quote

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.store import SafeStore as SafeStore

from .api import job_status as job_status
from .api import open_journal as open_journal
from .json import JOURNAL_BACKENDS as JOURNAL_BACKENDS
from .json import MAX_JOURNAL as MAX_JOURNAL
from .json import Journal as Journal
from .json import _decode_journal as _decode_journal
from .sqlite import SQLiteJournal as SQLiteJournal
from .sqlite import _read_sqlite_snapshot as _read_sqlite_snapshot
from .sqlite import sqlite_readonly_uri as sqlite_readonly_uri
