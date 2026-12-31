"""Tool argument models, numeric validators, and validation configuration."""

import math
from typing import Annotated, Any, cast

from mcp.server import MCPServer
from pydantic import Field

from gofile_tool import GofileError

PathInput = Annotated[str, Field(min_length=1, max_length=1024)]


CodeInput = Annotated[str, Field(min_length=1, max_length=256)]


KeyEnvInput = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
]


PageInput = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]


PageSizeInput = Annotated[int, Field(strict=True, ge=1, le=1000)]

SearchInput = Annotated[str, Field(min_length=1, max_length=256)]

# Described aliases for the two identifiers most tool signatures share. The description
# reaches the published JSON Schema, which is what MCP clients and directories read.
CONTENT_DESC = Annotated[
    CodeInput, Field(description="Gofile content id (the code in a share URL).")
]

FOLDER_DESC = Annotated[CodeInput, Field(description="Folder id owned by the token's account.")]

TimeInput = Annotated[int, Field(strict=True, ge=0, le=1_000_000_000_000)]


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _positive(label: str, value: Any) -> None:
    if not _finite(value) or value <= 0:
        raise GofileError("INVALID_INPUT", f"{label} must be a positive finite number")


def _non_negative(label: str, value: Any) -> None:
    if not _finite(value) or value < 0:
        raise GofileError("INVALID_INPUT", f"{label} must be a non-negative finite number")


def configure_argument_validation(server: MCPServer[Any]) -> None:
    """Apply strict validation at the SDK boundary."""
    for tool in server._tool_manager.list_tools():
        config = cast(dict[str, Any], tool.fn_metadata.arg_model.model_config)
        config.update(extra="forbid", hide_input_in_errors=True)
        tool.fn_metadata.arg_model.model_rebuild(force=True)
        tool.parameters = tool.fn_metadata.arg_model.model_json_schema()
