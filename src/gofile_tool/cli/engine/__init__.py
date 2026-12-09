"""Run commands in process; use the installed entrypoint to add a process watchdog."""

import os as os
import tempfile as tempfile
from argparse import Namespace as Namespace
from dataclasses import dataclass as dataclass
from typing import Any as Any
from typing import Optional as Optional
from typing import Sequence as Sequence
from typing import Union as Union
from typing import cast as cast

import requests as requests

from gofile_tool import i18n as i18n
from gofile_tool.api.contents import validate_listing_options as validate_listing_options
from gofile_tool.api.management import validate_search_bounds as validate_search_bounds
from gofile_tool.api.transport import network_failure_message as network_failure_message
from gofile_tool.cli.commands import execute as execute
from gofile_tool.cli.extended_commands import NO_TARGET as NO_TARGET
from gofile_tool.cli.option_policy import reject_unused_options as reject_unused_options
from gofile_tool.cli.output import emit as emit
from gofile_tool.cli.output import empty_envelope as empty_envelope
from gofile_tool.cli.output import output_mode as output_mode
from gofile_tool.cli.parser import ALIASES as ALIASES
from gofile_tool.cli.parser import build_parser as build_parser
from gofile_tool.cli.parser import configure_deadline as configure_deadline
from gofile_tool.client import Gofile as Gofile
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.paths import normalize_code as normalize_code

from .runner import _local_result as _local_result
from .runner import _map_exception as _map_exception
from .runner import _persist_token as _persist_token
from .runner import _prepare_command as _prepare_command
from .runner import _resolve_token as _resolve_token
from .runner import main as main
from .runner import run as run
from .tokens import _cleanup_token_export as _cleanup_token_export
from .tokens import _open_token_export as _open_token_export
from .tokens import _TokenExport as _TokenExport
from .tokens import _transfer_password as _transfer_password
from .tokens import save_token as save_token
from .validation import _validate_local_options as _validate_local_options
from .validation import _validate_request_options as _validate_request_options
from .validation import _validate_target as _validate_target
