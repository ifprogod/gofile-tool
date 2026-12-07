"""Keep compatibility exports; import Gofile from gofile_tool in new code."""

import requests

from gofile_tool.api.transport import decode_response
from gofile_tool.client import Gofile
from gofile_tool.filesystem.paths import (
    component,
    normalize_code,
    safe_destination,
    trusted_download_url,
)

__all__ = [
    "Gofile",
    "component",
    "decode_response",
    "normalize_code",
    "requests",
    "safe_destination",
    "trusted_download_url",
]
