"""Declarative guardrail policy for destructive local operations (`gft.policy.toml`).

The policy file is discovered as `--policy FILE`, then `$XDG_CONFIG_HOME/gofile-tool/
gft.policy.toml`, then `./gft.policy.toml`. A missing file means no guardrails; a present
but malformed file fails closed. `GFT_POLICY_BYPASS=1` skips enforcement and records the
bypass in the control-plane audit log, as documented in the automation contract.

Supported keys (unknown keys are rejected so a typo can never weaken the policy):

    deny = ["delete", "empty-recycle"]
    max_bytes_per_run = 50_000_000_000
    require_dry_run_first = ["archive-extract", "sync"]
    allow_overwrite = false
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from gofile_tool.errors import GofileError

POLICY_ENV_BYPASS = "GFT_POLICY_BYPASS"
POLICY_FILENAME = "gft.policy.toml"
_POLICY_KEYS = frozenset({"deny", "max_bytes_per_run", "require_dry_run_first", "allow_overwrite"})


class Policy:
    """Parsed guardrails for one policy file (all fields have safe defaults)."""

    def __init__(
        self,
        *,
        deny: tuple[str, ...] = (),
        max_bytes_per_run: Optional[int] = None,
        require_dry_run_first: tuple[str, ...] = (),
        allow_overwrite: bool = True,
        source: Optional[Path] = None,
    ) -> None:
        self.deny = deny
        self.max_bytes_per_run = max_bytes_per_run
        self.require_dry_run_first = require_dry_run_first
        self.allow_overwrite = allow_overwrite
        self.source = source


def _load_toml(text: str) -> dict[str, Any]:
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.9/3.10
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ModuleNotFoundError:
            raise GofileError(
                "INVALID_INPUT", "TOML policy files require Python 3.11+ or `pip install tomli`"
            ) from None
    try:
        data = tomllib.loads(text)
    except ValueError as exc:
        raise GofileError("INVALID_INPUT", f"gft.policy.toml is malformed: {exc}") from None
    # A TOML document is always a table, so `loads` yields a dict by grammar.
    return data


def _string_list(raw: Any, key: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or any(not isinstance(item, str) or not item for item in raw):
        raise GofileError("INVALID_INPUT", f"gft.policy.toml `{key}` must be a list of names")
    return tuple(raw)


def _command_list(raw: Any, key: str) -> tuple[str, ...]:
    """Validate a policy command list against the real command vocabulary.

    Enforcement matches exact command names, so a mistyped entry (`delte`)
    would silently never fire; reject unknown names instead.
    """
    names = _string_list(raw, key)
    # Imported lazily: the parser package must stay importable without the CLI.
    from gofile_tool.cli.extended_commands import COMMANDS as _EXTENDED
    from gofile_tool.cli.parser import ALIASES as _ALIASES
    from gofile_tool.cli.parser import COMMANDS as _CORE

    known = set(_CORE) | set(_EXTENDED) | set(_ALIASES)
    unknown = sorted({name for name in names if name not in known})
    if unknown:
        raise GofileError(
            "INVALID_INPUT",
            f"gft.policy.toml `{key}` contains unknown command name(s): {', '.join(unknown)}",
        )
    return names


def policy_path(explicit: Optional[str] = None) -> Optional[Path]:
    """Return the policy file to enforce, or `None` when none exists."""
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise GofileError("INVALID_INPUT", f"Policy file not found: {explicit}")
        return path
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    for candidate in (
        Path(config_home) / "gofile-tool" / POLICY_FILENAME,
        Path.cwd() / POLICY_FILENAME,
    ):
        if candidate.is_file():
            return candidate
    return None


def load_policy(explicit: Optional[str] = None) -> Optional[Policy]:
    """Parse the active policy file; `None` when no file exists."""
    path = policy_path(explicit)
    if path is None:
        return None
    data = _load_toml(path.read_text(encoding="utf-8"))
    unknown = sorted(set(data) - _POLICY_KEYS)
    if unknown:
        raise GofileError("INVALID_INPUT", f"gft.policy.toml unknown key(s): {', '.join(unknown)}")
    raw_bytes = data.get("max_bytes_per_run")
    if raw_bytes is not None and (
        not isinstance(raw_bytes, int) or isinstance(raw_bytes, bool) or raw_bytes <= 0
    ):
        raise GofileError(
            "INVALID_INPUT", "gft.policy.toml `max_bytes_per_run` must be a positive integer"
        )
    allow = data.get("allow_overwrite", True)
    if not isinstance(allow, bool):
        raise GofileError(
            "INVALID_INPUT", "gft.policy.toml `allow_overwrite` must be true or false"
        )
    return Policy(
        deny=_command_list(data.get("deny", []), "deny"),
        max_bytes_per_run=raw_bytes,
        require_dry_run_first=_command_list(
            data.get("require_dry_run_first", []), "require_dry_run_first"
        ),
        allow_overwrite=allow,
        source=path,
    )


def _audit_bypass(args: Any) -> None:
    """Record one policy bypass in the control-plane audit log (best effort)."""

    from gofile_tool.controlplane.audit import AuditLog

    path = getattr(args, "audit_log", None) or ".gft-controlplane-audit.jsonl"
    try:
        AuditLog(path).append(
            actor="local",
            action="policy_bypass",
            command=str(getattr(args, "cmd", "")),
            target=str(getattr(args, "target", "") or ""),
        )
    except (OSError, ValueError):
        # The bypass itself stays allowed; a full disk must not block the operator.
        return


def enforce_policy(args: Any) -> None:
    """Apply the active policy to one parsed command; raise `POLICY_DENIED` on refusal.

    Call this at the single dispatch choke point before any command runs, local or
    network. `GFT_POLICY_BYPASS=1` skips enforcement and audit-logs the bypass.
    """
    policy = load_policy(getattr(args, "policy", None))
    if policy is None:
        return
    if os.environ.get(POLICY_ENV_BYPASS) == "1":
        _audit_bypass(args)
        return
    command = str(getattr(args, "cmd", ""))
    source = str(policy.source) if policy.source else "gft.policy.toml"
    if command in policy.deny:
        raise GofileError(
            "POLICY_DENIED",
            f"`{command}` is denied by {source}; set {POLICY_ENV_BYPASS}=1 to override",
        )
    dry_run = bool(getattr(args, "dry_run", False))
    if command in policy.require_dry_run_first and not dry_run:
        raise GofileError(
            "POLICY_DENIED",
            f"`{command}` may only run with --dry-run under {source}; "
            f"set {POLICY_ENV_BYPASS}=1 to override",
        )
    if not policy.allow_overwrite and getattr(args, "force", False):
        raise GofileError(
            "POLICY_DENIED",
            f"--force would overwrite existing data and allow_overwrite is false in {source}; "
            f"set {POLICY_ENV_BYPASS}=1 to override",
        )


def planned_bytes_cap(policy_file: Optional[str]) -> Optional[int]:
    """Return the active `max_bytes_per_run`, or `None` when no cap applies."""
    if os.environ.get(POLICY_ENV_BYPASS) == "1":
        return None
    policy = load_policy(policy_file)
    if policy is None:
        return None
    return policy.max_bytes_per_run


def assert_bytes_planned(
    total_bytes: int, policy_file: Optional[str], *, cap: Optional[int] = None
) -> None:
    """Enforce `max_bytes_per_run` once a transfer plan's byte total is known.

    `cap` overrides the policy's own limit with a remaining budget: combined
    runs (for example bidirectional sync) check each direction against what is
    left of the per-run allowance instead of reusing the full limit twice.
    """
    if os.environ.get(POLICY_ENV_BYPASS) == "1":
        return
    policy = load_policy(policy_file)
    if policy is None:
        return
    limit = cap if cap is not None else policy.max_bytes_per_run
    if limit is None:
        return
    if total_bytes > limit:
        raise GofileError(
            "POLICY_DENIED",
            f"Planned {total_bytes} bytes exceeds max_bytes_per_run "
            f"{limit} in {policy.source or 'gft.policy.toml'}; "
            f"set {POLICY_ENV_BYPASS}=1 to override",
        )


def assert_path_bytes_planned(
    source: Any,
    policy_file: Optional[str],
    *,
    recursive: bool = True,
    selection: Any = None,
) -> None:
    """Preflight a local `source` against `max_bytes_per_run` before transferring.

    Transfer commands that do not go through the plain `upload` path (sync push,
    pack-upload, archive-upload, stream-upload) reach the same cap through this
    helper so a policy typo or alternate command cannot bypass the budget. The
    scan is skipped entirely when no cap is configured.
    """
    if planned_bytes_cap(policy_file) is None:
        return
    from gofile_tool.transfers.upload_plan import plan_upload

    plan = plan_upload(str(source), recursive=recursive, **(selection or {}))
    assert_bytes_planned(int(plan.get("total_bytes") or 0), policy_file)
