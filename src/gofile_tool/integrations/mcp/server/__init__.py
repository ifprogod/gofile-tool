"""MCP v2 server registration (`stdio` & `streamable-http`) with tools, resources, and strict bounds.

Compatibility façade: besides `create_server`, it re-exports every module-level name of the
pre-split `server.py`, each from the module that owns it now.
"""

import contextlib as contextlib
import json as json
import math as math
import os as os
import threading as threading
from pathlib import Path as Path
from typing import Annotated as Annotated
from typing import Any as Any
from typing import Callable as Callable
from typing import Iterator as Iterator
from typing import Mapping as Mapping
from typing import Optional as Optional
from typing import Union as Union
from typing import cast as cast

from mcp.server import MCPServer as MCPServer
from mcp.types import CallToolResult as CallToolResult
from mcp.types import ToolAnnotations as ToolAnnotations
from pydantic import Field as Field

from gofile_tool import Gofile as Gofile
from gofile_tool import GofileError as GofileError
from gofile_tool import __version__ as __version__
from gofile_tool.api.dedup import dedup_folder as dedup_folder
from gofile_tool.api.quota import compute_quota as compute_quota
from gofile_tool.filesystem.paths import normalize_code as normalize_code
from gofile_tool.gateways.range_util import fetch_remote_slice as fetch_remote_slice
from gofile_tool.integrations.mcp.execution import OperationRunner as OperationRunner
from gofile_tool.integrations.mcp.execution import authorize_resource as authorize_resource
from gofile_tool.integrations.mcp.policy import allowed_path as allowed_path
from gofile_tool.integrations.mcp.policy import configured_root as configured_root
from gofile_tool.integrations.mcp.policy import journal_summary as journal_summary
from gofile_tool.transfers.pack import pack_inspect as pack_inspect
from gofile_tool.transfers.planning import select_files as select_files
from gofile_tool.transfers.repo import repo_snapshots as repo_snapshots
from gofile_tool.transfers.upload_plan import plan_upload as plan_upload

from .factory import create_server as create_server
from .limits import DOWNLOAD_RATE as DOWNLOAD_RATE
from .limits import DOWNLOAD_WORKERS as DOWNLOAD_WORKERS
from .limits import MAX_FILE_BYTES as MAX_FILE_BYTES
from .limits import MAX_RESOURCE_PREVIEW_BYTES as MAX_RESOURCE_PREVIEW_BYTES
from .limits import MAX_SCAN_DEPTH as MAX_SCAN_DEPTH
from .limits import MAX_SCAN_ENTRIES as MAX_SCAN_ENTRIES
from .limits import METADATA_PAGE_SIZE as METADATA_PAGE_SIZE
from .limits import OPERATION_DEADLINE as OPERATION_DEADLINE
from .limits import REQUEST_TIMEOUT as REQUEST_TIMEOUT
from .models import CodeInput as CodeInput
from .models import KeyEnvInput as KeyEnvInput
from .models import PageInput as PageInput
from .models import PageSizeInput as PageSizeInput
from .models import PathInput as PathInput
from .models import _finite as _finite
from .models import _non_negative as _non_negative
from .models import _positive as _positive
from .models import configure_argument_validation as configure_argument_validation
