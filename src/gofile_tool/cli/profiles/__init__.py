"""Bounded, declarative CLI profiles. Never execute configuration as code."""

import argparse as argparse
import json as json
import os as os
import re as re
import stat as stat
from pathlib import Path as Path
from typing import Any as Any
from typing import Optional as Optional
from typing import Sequence as Sequence
from urllib.parse import urlsplit as urlsplit

from gofile_tool.cli.output import emit as emit
from gofile_tool.cli.output import empty_envelope as empty_envelope
from gofile_tool.cli.vocabulary import FRONTEND_NAMES as FRONTEND_NAMES
from gofile_tool.cli.vocabulary import FrontendParser as FrontendParser
from gofile_tool.cli.vocabulary import frontend_command as frontend_command
from gofile_tool.errors import GofileError as GofileError

from .arguments import expand as expand
from .cli import dispatch as dispatch
from .cli import profile_main as profile_main
from .cli import profile_parser as profile_parser
from .model import FORBIDDEN as FORBIDDEN
from .model import MAX_CONFIG as MAX_CONFIG
from .model import _invalid as _invalid
from .model import _parser_for as _parser_for
from .model import default_path as default_path
from .model import load as load
from .model import profile_arguments as profile_arguments
