"""Define CLI vocabulary and input policy independently from command execution."""

import argparse as argparse
import json as json
import sys as sys
from typing import NoReturn as NoReturn
from typing import Optional as Optional
from typing import Sequence as Sequence

from gofile_tool import __version__ as __version__
from gofile_tool.api.contents import SORT_FIELDS as SORT_FIELDS
from gofile_tool.authentication.provider import AUTH_MODES as AUTH_MODES
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS  # noqa: F401
from gofile_tool.cli.output import HelpStream as HelpStream
from gofile_tool.cli.units import byte_rate as byte_rate
from gofile_tool.cli.units import byte_size as byte_size
from gofile_tool.cli.units import duration as duration
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS as UPLOAD_REGIONS

from .build import _help_example as _help_example
from .build import build_parser as build_parser
from .build import command_help_text as command_help_text
from .build import configure_deadline as configure_deadline
from .build import help_text_for_argv as help_text_for_argv
from .build import supplied_option_dests as supplied_option_dests
from .options import _add_authentication_arguments as _add_authentication_arguments
from .options import _add_limit_arguments as _add_limit_arguments
from .options import _add_management_arguments as _add_management_arguments
from .options import _add_output_arguments as _add_output_arguments
from .spec import ALIASES as ALIASES
from .spec import COMMANDS as COMMANDS
from .spec import Parser as Parser
from .transfer import _add_transfer_arguments as _add_transfer_arguments
