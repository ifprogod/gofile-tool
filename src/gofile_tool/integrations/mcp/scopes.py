"""OAuth-style scope and approval policy for MCP tool calls.

Scopes are additive and map every registered tool to one capability; high-risk operations can
additionally require a single-use approval token before execution. The legacy boolean policy remains
supported.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Iterable
from typing import Any

from gofile_tool.errors import GofileError

SCOPES = {
    "gofile:read": "Read public metadata and download content",
    "gofile:account:read": "Read account and quota metadata",
    "gofile:tree:read": "Traverse account folder trees",
    "gofile:write": "Upload, create folders, and copy content",
    "gofile:delete": "Delete files or folders (destructive)",
    "gofile:plan": "Create local pack/sync plans without network mutation",
    "gofile:repo": "Read local repository metadata",
    "gofile:resources": "Read MCP resources and templates",
    "gofile:admin": "Manage MCP policy and approval grants",
}

SCOPE_FOR_TOOL = {
    # Current server tool names.
    "gofile_plan_upload": "gofile:plan",
    "gofile_job_status": "gofile:plan",
    "gofile_info": "gofile:read",
    "gofile_tree": "gofile:tree:read",
    "gofile_quota": "gofile:account:read",
    "gofile_dedup": "gofile:account:read",
    "gofile_search": "gofile:account:read",
    "gofile_links": "gofile:account:read",
    "gofile_pack_inspect": "gofile:read",
    "gofile_repo_snapshots": "gofile:repo",
    "gofile_download": "gofile:read",
    "gofile_upload": "gofile:write",
    # Aliases kept for older tool names.
    "gofile_stat": "gofile:read",
    "gofile_ls": "gofile:read",
    "gofile_list": "gofile:account:read",
    "gofile_whoami": "gofile:account:read",
    "gofile_plan": "gofile:plan",
    "gofile_mkdir": "gofile:write",
    "gofile_copy": "gofile:write",
    "gofile_delete": "gofile:delete",
    "gofile_repo": "gofile:repo",
    "gofile_resources": "gofile:resources",
}

DEFAULT_APPROVAL_SCOPES = frozenset({"gofile:delete", "gofile:admin"})


class ScopePolicy:
    """Granted MCP scopes and single-use approval tokens for high-risk tools."""

    def __init__(
        self,
        granted: Iterable[str],
        *,
        require_approval: Iterable[str] = DEFAULT_APPROVAL_SCOPES,
        approval_ttl_seconds: int = 300,
    ) -> None:
        unknown = set(granted) - set(SCOPES)
        if unknown:
            raise GofileError("INVALID_INPUT", f"Unknown MCP scopes: {sorted(unknown)}")
        unknown_approval = set(require_approval) - set(SCOPES)
        if unknown_approval:
            raise GofileError(
                "INVALID_INPUT", f"Unknown approval scopes: {sorted(unknown_approval)}"
            )
        if approval_ttl_seconds <= 0:
            raise GofileError("INVALID_INPUT", "Approval TTL must be positive")
        self.granted = frozenset(granted)
        self.require_approval = frozenset(require_approval)
        self.approval_ttl_seconds = approval_ttl_seconds
        self._approvals: dict[str, tuple[str, str, float]] = {}
        self._lock = threading.Lock()

    def scope_for(self, tool: str) -> str:
        """Return the scope registered for `tool`."""
        scope = SCOPE_FOR_TOOL.get(tool)
        if scope is None:
            raise GofileError("INVALID_INPUT", f"No MCP scope registered for tool {tool!r}")
        return scope

    def authorize(self, tool: str, *, approval_token: str | None = None) -> None:
        """Raise unless the tool's scope is granted and any required approval token is valid."""
        scope = self.scope_for(tool)
        if scope not in self.granted:
            raise GofileError("AUTH_REQUIRED", f"MCP scope {scope!r} is required for tool {tool!r}")
        if scope not in self.require_approval:
            return
        if not approval_token:
            raise GofileError(
                "APPROVAL_REQUIRED",
                f"Tool {tool!r} requires a single-use approval token for scope {scope!r}",
            )
        with self._lock:
            grant = self._approvals.get(approval_token)
            if grant is None:
                raise GofileError("AUTH_REQUIRED", "Unknown or expired approval token")
            granted_scope, granted_tool, expires = grant
            if time.time() > expires:
                self._approvals.pop(approval_token, None)
                raise GofileError("AUTH_REQUIRED", "Approval token has expired")
            if granted_scope != scope or (granted_tool and granted_tool != tool):
                raise GofileError("AUTH_REQUIRED", "Approval token does not cover this tool")
            del self._approvals[approval_token]

    def issue_approval(
        self, tool: str, *, ttl_seconds: int | None = None, admin_scope: str = "gofile:admin"
    ) -> dict[str, Any]:
        """Issue a short-lived single-use token for a high-risk tool."""
        if admin_scope not in self.granted:
            raise GofileError("AUTH_REQUIRED", "Approving requires gofile:admin scope")
        scope = self.scope_for(tool)
        token = secrets.token_urlsafe(32)
        ttl = self.approval_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl <= 0:
            raise GofileError("INVALID_INPUT", "Approval TTL must be positive")
        expires = time.time() + ttl
        with self._lock:
            self._approvals[token] = (scope, tool, expires)
        return {
            "token": token,
            "tool": tool,
            "scope": scope,
            "expires_at": expires,
            "single_use": True,
        }

    def revoke_expired(self) -> int:
        """Drop expired approval tokens and return how many were removed."""
        now = time.time()
        with self._lock:
            expired = [
                token for token, (_scope, _tool, exp) in self._approvals.items() if exp < now
            ]
            for token in expired:
                self._approvals.pop(token, None)
        return len(expired)

    def describe(self) -> dict[str, Any]:
        """Return the granted, available, and approval-gated scopes and pending approvals."""
        return {
            "granted": sorted(self.granted),
            "available": SCOPES,
            "approval_required": sorted(self.require_approval),
            "pending_approvals": len(self._approvals),
        }


def policy_from_legacy(
    *,
    allow_network: bool = False,
    allow_account: bool = False,
    allow_tree: bool = False,
    allow_pack: bool = True,
    allow_repo: bool = True,
    allow_resources: bool = True,
    allow_upload: bool = False,
    allow_delete: bool = False,
    allow_admin: bool = False,
) -> ScopePolicy:
    """Build a scope policy from the legacy `--allow-*` launcher flags."""
    granted: set[str] = set()
    if allow_network:
        granted.add("gofile:read")
    if allow_account:
        granted.add("gofile:account:read")
    if allow_tree:
        granted.add("gofile:tree:read")
    if allow_pack:
        granted.add("gofile:plan")
    if allow_repo:
        granted.add("gofile:repo")
    if allow_resources:
        granted.add("gofile:resources")
    if allow_upload:
        granted.add("gofile:write")
    if allow_delete:
        granted.add("gofile:delete")
    if allow_admin:
        granted.add("gofile:admin")
    return ScopePolicy(granted)
