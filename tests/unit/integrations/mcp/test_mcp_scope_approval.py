"""MCP scopes: tool-to-scope mapping, legacy policy, approval."""

from __future__ import annotations

import time

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.integrations.mcp.scopes import (
    SCOPE_FOR_TOOL,
    SCOPES,
    ScopePolicy,
    policy_from_legacy,
)


def test_mcp_scopes_and_approval() -> None:
    assert "gofile:delete" in SCOPES
    assert SCOPE_FOR_TOOL["gofile_delete"] == "gofile:delete"
    policy = ScopePolicy({"gofile:read", "gofile:delete", "gofile:admin"})
    policy.authorize("gofile_stat")
    with pytest.raises(GofileError):
        policy.authorize("gofile_upload")
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete")
    grant = policy.issue_approval("gofile_delete")
    policy.authorize("gofile_delete", approval_token=grant["token"])
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token=grant["token"])
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token="bogus")
    short = ScopePolicy({"gofile:delete", "gofile:admin"}, approval_ttl_seconds=1)
    grant = short.issue_approval("gofile_delete")
    time.sleep(1.05)
    with pytest.raises(GofileError):
        short.authorize("gofile_delete", approval_token=grant["token"])
    short.issue_approval("gofile_delete", ttl_seconds=1)
    time.sleep(1.05)
    assert short.revoke_expired() == 1
    with pytest.raises(GofileError):
        short.issue_approval("gofile_delete", ttl_seconds=0)
    with pytest.raises(GofileError):
        short.issue_approval("gofile_delete", admin_scope="gofile:read")
    with pytest.raises(GofileError):
        short.scope_for("unknown")
    assert short.describe()["pending_approvals"] == 0
    with pytest.raises(GofileError):
        ScopePolicy({"bogus"})
    with pytest.raises(GofileError):
        ScopePolicy(set(), require_approval={"bogus"})
    with pytest.raises(GofileError):
        ScopePolicy(set(), approval_ttl_seconds=0)
    mismatched = ScopePolicy(
        {"gofile:delete", "gofile:admin", "gofile:read"}, require_approval={"gofile:delete"}
    )
    token = mismatched.issue_approval("gofile_delete")["token"]
    with pytest.raises(GofileError):
        ScopePolicy({"gofile:read", "gofile:delete"}).authorize(
            "gofile_delete", approval_token=token
        )
    legacy = policy_from_legacy(
        allow_network=True,
        allow_account=True,
        allow_tree=True,
        allow_pack=True,
        allow_repo=True,
        allow_resources=True,
        allow_upload=True,
        allow_delete=True,
        allow_admin=True,
    )
    assert legacy.granted == frozenset(SCOPES)
    empty = policy_from_legacy(allow_pack=False, allow_repo=False, allow_resources=False)
    assert empty.granted == frozenset()


def test_mcp_scope_mismatch_token() -> None:
    policy = ScopePolicy({"gofile:delete", "gofile:admin"}, approval_ttl_seconds=100)
    token = policy.issue_approval("gofile_delete")["token"]
    policy._approvals[token] = ("gofile:read", "gofile_delete", 9999999999)
    with pytest.raises(GofileError):
        policy.authorize("gofile_delete", approval_token=token)
