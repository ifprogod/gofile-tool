"""MCP resource handlers: bounded remote previews plus local quota/config/last-run views."""

import json
import os
import threading
from pathlib import Path
from typing import Any, cast

from gofile_tool.filesystem.paths import normalize_code
from gofile_tool.gateways.http_ranges import fetch_remote_slice
from gofile_tool.integrations.mcp.execution import authorize_resource

from .context import _ServerContext
from .limits import MAX_RESOURCE_PREVIEW_BYTES


def register_resources(ctx: _ServerContext) -> None:
    """Register the bounded content preview enabled by `--allow-resources`."""

    @ctx.server.resource(
        "gofile://content/{code}",
        name="gofile_content_preview",
        description="Bounded read-only metadata or <=64 KiB UTF-8 preview of authorized Gofile content",
        mime_type="application/json",
    )
    async def read_gofile_resource(code: str) -> str:
        """Read one bounded preview under the resource scope, admission slot and redaction."""
        authorize_resource(ctx.scope_policy)

        def operation(cancel: threading.Event) -> str:
            """Return one bounded preview or a short file listing for the requested content."""
            with ctx.client(cancel) as c:
                norm = normalize_code(code)
                items = c.walk(norm, password=ctx.password)
                if len(items) == 1 and int(items[0].get("size") or 0) <= MAX_RESOURCE_PREVIEW_BYTES:
                    f = items[0]
                    sz = int(f.get("size") or 0)
                    raw = fetch_remote_slice(c, str(f.get("link") or ""), 0, sz) if sz > 0 else b""
                    return json.dumps(
                        {
                            "code": norm,
                            "name": f.get("name"),
                            "size": sz,
                            "preview_utf8": raw.decode("utf-8", errors="replace"),
                        }
                    )
                return json.dumps(
                    {
                        "code": norm,
                        "file_count": len(items),
                        "files": [
                            {"name": f.get("name"), "size": f.get("size"), "md5": f.get("md5")}
                            for f in items[:100]
                        ],
                    }
                )

        return cast(str, await ctx.runner.read(operation))

    @ctx.server.resource(
        "gft://quota",
        name="gft_quota",
        description="Account quota snapshot for the configured token (read-only)",
        mime_type="application/json",
    )
    async def read_gft_quota() -> str:
        """Read the account quota under the resource and account scopes."""
        authorize_resource(ctx.scope_policy)

        def operation(cancel: threading.Event) -> str:
            """Return the quota report for the configured token."""
            from gofile_tool.api.quota import compute_quota

            with ctx.client(cancel) as c:
                return json.dumps(compute_quota(c))

        return cast(str, await ctx.runner.read(operation))

    @ctx.server.resource(
        "gft://config",
        name="gft_config",
        description="Effective non-secret local configuration (version, policy, XDG roots)",
        mime_type="application/json",
    )
    async def read_gft_config() -> str:
        """Read the redacted local configuration; never exposes tokens or secrets."""
        authorize_resource(ctx.scope_policy)

        def operation(cancel: threading.Event) -> str:
            """Assemble the allowlisted configuration view."""
            from gofile_tool import __version__
            from gofile_tool.i18n import LANG
            from gofile_tool.policy import load_policy, policy_path

            active = policy_path()
            policy = load_policy()
            config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
            state_home = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
            cache_home = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
            return json.dumps(
                {
                    "version": __version__,
                    "lang": LANG,
                    "policy": {
                        "path": str(active) if active else None,
                        "deny": list(policy.deny) if policy else [],
                        "max_bytes_per_run": policy.max_bytes_per_run if policy else None,
                        "require_dry_run_first": (
                            list(policy.require_dry_run_first) if policy else []
                        ),
                        "allow_overwrite": policy.allow_overwrite if policy else True,
                    },
                    "xdg": {
                        "config_home": config_home,
                        "state_home": state_home,
                        "cache_home": cache_home,
                    },
                    "bypass_configured": bool(os.environ.get("GFT_POLICY_BYPASS")),
                }
            )

        return cast(str, await ctx.runner.read(operation))

    @ctx.server.resource(
        "gft://last-run",
        name="gft_last_run",
        description="Most recent local upload idempotency intent (state and stored result)",
        mime_type="application/json",
    )
    async def read_gft_last_run() -> str:
        """Read the newest intent journal record from XDG state (local only)."""
        authorize_resource(ctx.scope_policy)

        def operation(cancel: threading.Event) -> str:
            """Return the newest intent record, bounding oversized results."""
            from gofile_tool.transfers.intent import _state_dir

            # A writable state directory must not be able to redirect this read:
            # skip symlinks outright (the glob and `stat` would otherwise follow
            # them) so `gft://last-run` only ever serves regular intent files.
            candidates = [
                path
                for path in (_state_dir()).glob("*.json")
                if not path.is_symlink() and path.is_file()
            ]
            intents = sorted(
                candidates,
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            if not intents:
                return json.dumps({"present": False})
            newest = intents[0]
            raw = newest.read_bytes()
            if len(raw) > MAX_RESOURCE_PREVIEW_BYTES:
                return json.dumps(
                    {
                        "present": True,
                        "file": newest.name,
                        "bytes": len(raw),
                        "truncated": True,
                        "head_utf8": raw[:MAX_RESOURCE_PREVIEW_BYTES].decode(
                            "utf-8", errors="replace"
                        ),
                    }
                )
            try:
                record: Any = json.loads(raw)
            except ValueError:
                return json.dumps({"present": True, "file": newest.name, "malformed": True})
            return json.dumps({"present": True, "file": newest.name, "record": record})

        return cast(str, await ctx.runner.read(operation))
