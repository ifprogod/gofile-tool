"""Enforce hard CLI deadlines outside blocking DNS, socket, and browser operations."""

import json as json
import os as os
import signal as signal
import sys as sys
import threading as threading
from argparse import Namespace as Namespace
from contextlib import contextmanager as contextmanager
from contextlib import nullcontext as nullcontext
from contextlib import suppress as suppress
from typing import Any as Any
from typing import ContextManager as ContextManager
from typing import Iterator as Iterator
from typing import NoReturn as NoReturn
from typing import Optional as Optional
from typing import Sequence as Sequence
from typing import Union as Union
from typing import cast as cast

from gofile_tool import i18n as i18n
from gofile_tool.cli.output import emit as emit
from gofile_tool.cli.output import empty_envelope as empty_envelope
from gofile_tool.cli.output import output_mode as output_mode
from gofile_tool.cli.output import write_help as write_help
from gofile_tool.cli.parser import ALIASES as ALIASES
from gofile_tool.cli.parser import build_parser as build_parser
from gofile_tool.cli.parser import configure_deadline as configure_deadline
from gofile_tool.cli.parser import help_text_for_argv as help_text_for_argv
from gofile_tool.errors import GofileError as GofileError

from .entry import entrypoint as entrypoint
from .entry import watch as watch
from .process import stderr_tail as stderr_tail
from .process import terminate_tree as terminate_tree
from .process import termination_guard as termination_guard
from .process import windows_taskkill_path as windows_taskkill_path
from .worker import _build_worker_request as _build_worker_request
from .worker import _process_worker_result as _process_worker_result
from .worker import _read_token_stdin as _read_token_stdin
