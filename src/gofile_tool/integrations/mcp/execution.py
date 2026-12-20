"""Bounded tool execution, cancellation propagation and response redaction."""

import asyncio
import json
import threading
from typing import Any, Callable, Optional

from mcp.server.mcpserver.exceptions import ResourceError
from mcp.types import CallToolResult, TextContent

from gofile_tool.errors import GofileError

MAX_RESULT_BYTES = 128 * 1024
TOOL_RESULT_SCHEMA_V1: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:gofile-tool:mcp-result:v1",
    "title": "GofileToolMCPResultV1",
    "type": "object",
    "oneOf": [
        {
            "type": "object",
            "properties": {"ok": {"const": True}, "data": {}},
            "required": ["ok", "data"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "ok": {"const": False},
                "error": {
                    "type": "object",
                    "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
                    "required": ["code", "message"],
                    "additionalProperties": False,
                },
            },
            "required": ["ok", "error"],
            "additionalProperties": False,
        },
    ],
}
GENERIC_FAILURE = "The operation failed; inspect the error code."
_BROWSER_SETUP_HELP = (
    "Website token generation is unavailable. Either switch to `--auth-mode quickjs` with "
    "`pip install 'gofile-tool[quickjs]'`, or install the browser extra with "
    "`pip install 'gofile-tool[browser]'`, run `python -m playwright install chromium`, "
    "and on Linux run `python -m playwright install-deps chromium`."
)
SAFE_ERROR_MESSAGES = {
    "ACCESS_DENIED": (
        "Gofile denied access. Check the account token, account permissions and content ID; "
        "an HTTP 401 does not confirm whether the content ID exists."
    ),
    "PREMIUM_REQUIRED": (
        "Gofile reports an account-tier restriction for this operation. Check the operation "
        "and account entitlement; this is enforced by the service."
    ),
    "AUTH_REQUIRED": (
        "Network tools require explicit --allow-network and GOFILE_TOKEN. A guest token may "
        "have less access than an owner token."
    ),
    "WEBSITE_TOKEN_UNAVAILABLE": _BROWSER_SETUP_HELP,
    "INVALID_INPUT": (
        "The request was rejected as invalid: check arguments, paths and operator limits "
        "such as --max-file-bytes."
    ),
}


def safe_error_message(code: Optional[str]) -> str:
    """Return fixed remediation text for an error code, never exception details."""
    return SAFE_ERROR_MESSAGES.get(code or "", GENERIC_FAILURE)


def authorize_resource(scope_policy: Optional[Any]) -> None:
    """Enforce the `gofile:resources` scope before a resource read is admitted."""
    if scope_policy is None:
        return
    try:
        scope_policy.authorize("gofile_resources")
    except GofileError as error:
        raise ResourceError(f"{error.code}: resource read is not permitted by policy") from None


def build_result(
    data: object = None,
    code: Optional[str] = None,
    *,
    max_bytes: Optional[int] = None,
) -> CallToolResult:
    """Bound output and expose only fixed remediation text, never exception details."""
    limit = max_bytes if max_bytes is not None else MAX_RESULT_BYTES
    body = (
        {
            "ok": False,
            "error": {
                "code": code,
                "message": safe_error_message(code),
            },
        }
        if code
        else {"ok": True, "data": data}
    )
    text = json.dumps(body, ensure_ascii=True)
    if len(text.encode()) > limit:
        if code == "RESULT_TOO_LARGE":
            # The ceiling cannot hold even the failure envelope; return it untruncated
            # instead of recursing.
            return CallToolResult(
                content=[TextContent(type="text", text=text)],
                structured_content=body,
                is_error=True,
            )
        return build_result(code="RESULT_TOO_LARGE", max_bytes=limit)
    return CallToolResult(
        content=[TextContent(type="text", text=text)], structured_content=body, is_error=bool(code)
    )


class OperationRunner:
    """Admit up to `max_concurrent` blocking operations until workers exit."""

    def __init__(self, max_concurrent: int = 1, max_result_bytes: Optional[int] = None) -> None:
        if type(max_concurrent) is not int or max_concurrent < 1:
            raise GofileError("INVALID_INPUT", "max_concurrent must be >= 1")
        self._sem = threading.BoundedSemaphore(max_concurrent)
        self._max_result_bytes = max_result_bytes

    async def run(self, operation: Callable[[threading.Event], object]) -> CallToolResult:
        """Run one blocking tool operation under admission control and return its result."""
        if not self._sem.acquire(blocking=False):
            return build_result(code="BUSY", max_bytes=self._max_result_bytes)
        cancel = threading.Event()

        def work() -> CallToolResult:
            """Run the operation in a worker thread and return its bounded result."""
            try:
                return build_result(operation(cancel), max_bytes=self._max_result_bytes)
            except GofileError as error:
                return build_result(code=error.code, max_bytes=self._max_result_bytes)
            except Exception:
                # Protocol boundaries must not serialize arbitrary exception text.
                return build_result(code="INTERNAL_ERROR", max_bytes=self._max_result_bytes)
            finally:
                self._sem.release()

        task = asyncio.create_task(asyncio.to_thread(work))
        try:
            # Cancellation must not discard a queued worker before it can release the semaphore. A
            # running worker retains admission until it exits.
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel.set()
            raise

    async def read(self, operation: Callable[[threading.Event], object]) -> object:
        """Run a blocking resource read under the same admission and redaction rules as tools."""
        if not self._sem.acquire(blocking=False):
            raise ResourceError("BUSY: another operation is already running")
        cancel = threading.Event()

        def work() -> tuple[Optional[ResourceError], object]:
            """Run the resource read in a worker thread and return its failure or value."""
            try:
                return None, operation(cancel)
            except GofileError as error:
                return ResourceError(f"{error.code}: {safe_error_message(error.code)}"), None
            except Exception:
                # Protocol boundaries must not serialize arbitrary exception text.
                return ResourceError(f"INTERNAL_ERROR: {GENERIC_FAILURE}"), None
            finally:
                self._sem.release()

        task = asyncio.create_task(asyncio.to_thread(work))
        try:
            failure, value = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel.set()
            raise
        if failure is not None:
            raise failure
        return value
