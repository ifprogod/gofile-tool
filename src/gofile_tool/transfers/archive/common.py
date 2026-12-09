"""Shared constants and optional-compressor lookup for archive transfers."""

import importlib
from typing import Any

from gofile_tool.errors import GofileError

INDEX_SUFFIX = ".gftidx.json"


def _zstd_module() -> Any:
    try:
        return importlib.import_module("zstandard")
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "Zstandard archives (.tar.zst) require `pip install 'gofile-tool[zstd]'`",
        ) from None
