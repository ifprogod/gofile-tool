"""Tool argument models, numeric validators, and validation configuration."""

import math
from typing import Annotated, Any, cast

from mcp.server import MCPServer
from pydantic import Field, ValidationError

from gofile_tool import GofileError

from ..execution import build_result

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
        schema = tool.fn_metadata.arg_model.model_json_schema()
        # A schema with properties but no `required` array leaves the contract ambiguous: a
        # caller cannot tell "no argument is mandatory" from "this publisher forgot". Declare
        # it explicitly when every argument has a default (pydantic omits the empty list).
        if schema.get("properties") and "required" not in schema:
            schema["required"] = []
        tool.parameters = schema


def install_argument_envelope(server: MCPServer[Any]) -> None:
    """Answer an argument-validation failure with the documented envelope, not a pydantic dump.

    The SDK validates arguments inside ``Tool.run`` and the failure surfaces as
    ``Error executing tool <name>: 1 validation error for <name>Arguments ...`` — an internal
    model name and a field path, wrapped in a string, on a channel the documented contract
    says is always ``{"ok": false, "error": {...}}``. Validating first lets every rejection
    come back as ``INVALID_INPUT`` with the fixed remediation text and ``isError: true``.
    """
    manager = server._tool_manager
    original = manager.call_tool

    async def call_tool(
        name: str, arguments: dict[str, Any], context: Any, convert_result: bool = False
    ) -> Any:
        tool = manager.get_tool(name)
        if tool is not None:
            try:
                tool.fn_metadata.arg_model.model_validate(arguments or {})
            except ValidationError:
                return build_result(code="INVALID_INPUT")
        return await original(name, arguments, context, convert_result=convert_result)

    manager.call_tool = call_tool  # type: ignore[method-assign]  # instance-level wrapper
