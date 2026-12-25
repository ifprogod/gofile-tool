"""MCP server API with lazy compatibility exports.

Importing ``create_server`` no longer eagerly imports every operation adapter
and legacy re-export. Accessing an exported name still loads its owning module
on demand, preserving the package-level API.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gofile_tool import Gofile as Gofile
    from gofile_tool import GofileError as GofileError
    from gofile_tool import __version__ as __version__
    from gofile_tool.api.dedup import dedup_folder as dedup_folder
    from gofile_tool.api.quota import compute_quota as compute_quota
    from gofile_tool.filesystem.paths import normalize_code as normalize_code
    from gofile_tool.gateways.http_ranges import fetch_remote_slice as fetch_remote_slice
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

_EXPORTS: dict[str, tuple[str, str | None]] = {
    "Gofile": ("gofile_tool", "Gofile"),
    "GofileError": ("gofile_tool", "GofileError"),
    "__version__": ("gofile_tool", "__version__"),
    "dedup_folder": ("gofile_tool.api.dedup", "dedup_folder"),
    "compute_quota": ("gofile_tool.api.quota", "compute_quota"),
    "normalize_code": ("gofile_tool.filesystem.paths", "normalize_code"),
    "fetch_remote_slice": ("gofile_tool.gateways.http_ranges", "fetch_remote_slice"),
    "OperationRunner": ("gofile_tool.integrations.mcp.execution", "OperationRunner"),
    "authorize_resource": ("gofile_tool.integrations.mcp.execution", "authorize_resource"),
    "allowed_path": ("gofile_tool.integrations.mcp.policy", "allowed_path"),
    "configured_root": ("gofile_tool.integrations.mcp.policy", "configured_root"),
    "journal_summary": ("gofile_tool.integrations.mcp.policy", "journal_summary"),
    "pack_inspect": ("gofile_tool.transfers.pack", "pack_inspect"),
    "select_files": ("gofile_tool.transfers.planning", "select_files"),
    "repo_snapshots": ("gofile_tool.transfers.repo", "repo_snapshots"),
    "plan_upload": ("gofile_tool.transfers.upload_plan", "plan_upload"),
    "create_server": (".factory", "create_server"),
    "DOWNLOAD_RATE": (".limits", "DOWNLOAD_RATE"),
    "DOWNLOAD_WORKERS": (".limits", "DOWNLOAD_WORKERS"),
    "MAX_FILE_BYTES": (".limits", "MAX_FILE_BYTES"),
    "MAX_RESOURCE_PREVIEW_BYTES": (".limits", "MAX_RESOURCE_PREVIEW_BYTES"),
    "MAX_SCAN_DEPTH": (".limits", "MAX_SCAN_DEPTH"),
    "MAX_SCAN_ENTRIES": (".limits", "MAX_SCAN_ENTRIES"),
    "METADATA_PAGE_SIZE": (".limits", "METADATA_PAGE_SIZE"),
    "OPERATION_DEADLINE": (".limits", "OPERATION_DEADLINE"),
    "REQUEST_TIMEOUT": (".limits", "REQUEST_TIMEOUT"),
    "CodeInput": (".models", "CodeInput"),
    "KeyEnvInput": (".models", "KeyEnvInput"),
    "PageInput": (".models", "PageInput"),
    "PageSizeInput": (".models", "PageSizeInput"),
    "PathInput": (".models", "PathInput"),
    "_finite": (".models", "_finite"),
    "_non_negative": (".models", "_non_negative"),
    "_positive": (".models", "_positive"),
    "configure_argument_validation": (".models", "configure_argument_validation"),
    "resources": (".resources", None),
    "context": (".context", None),
    "factory": (".factory", None),
    "limits": (".limits", None),
    "models": (".models", None),
    "prompts": (".prompts", None),
    "tools_local": (".tools_local", None),
    "tools_remote": (".tools_remote", None),
    "tools_repo": (".tools_repo", None),
    "tools_upload": (".tools_upload", None),
}

__all__ = [name for name in _EXPORTS if not name.startswith("_")]


def __getattr__(name: str) -> Any:
    """Load a package-level compatibility export only when requested."""
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    module = import_module(module_name, __name__)
    value = module if attribute is None else getattr(module, attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Include lazy compatibility exports in interactive discovery."""
    return sorted(set(globals()) | set(_EXPORTS))
