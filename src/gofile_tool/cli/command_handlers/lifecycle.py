"""Job lifecycle, directory watch, and Git LFS transfer handlers."""

import sys
from argparse import Namespace
from typing import Any

from gofile_tool.errors import GofileError


def run_lifecycle_command(client: Any, args: Namespace) -> dict[str, Any]:
    """Run the `audit`, `keepalive`, or `heal` lifecycle action."""
    from gofile_tool.jobs.lifecycle import lifecycle_audit, lifecycle_heal, lifecycle_keepalive

    action = getattr(args, "lifecycle_action", "audit")
    if action == "audit":
        mirror_dir = args.out if args.out and args.out != "." else None
        return lifecycle_audit(
            client,
            args.target,
            warn_within_seconds=int(getattr(args, "warn_days", 7)) * 86400,
            local_mirror=mirror_dir,
        )
    if action == "keepalive":
        if not args.yes:
            raise GofileError(
                "INVALID_INPUT", "lifecycle keepalive mutates expiry and requires --yes"
            )
        return lifecycle_keepalive(
            client,
            args.target,
            extend_seconds=int(getattr(args, "extend_days", 30)) * 86400,
        )
    if action == "heal":
        if not args.folder_id:
            raise GofileError(
                "INVALID_INPUT",
                "lifecycle heal requires LOCAL_MIRROR target and --folder-id FOLDER_ID",
            )
        return lifecycle_heal(
            client,
            args.target,
            args.folder_id,
            workers=min(args.workers, 256),
            hash_cache=getattr(args, "hash_cache", None),
        )
    raise GofileError("INVALID_INPUT", f"Unsupported lifecycle action: {action!r}")


def run_watch_command(client: Any, args: Namespace, selection: dict[str, Any]) -> dict[str, Any]:
    """Watch a local directory and mirror new or changed files into a remote folder."""
    from gofile_tool.jobs.watcher import watch_directory

    if not args.folder_id:
        raise GofileError("INVALID_INPUT", "watch requires --folder-id FOLDER_ID")

    def report(exc: Exception) -> None:
        """Print one watch error to standard error."""
        print(f"gft watch: {exc}", file=sys.stderr)

    return watch_directory(
        client,
        args.target,
        args.folder_id,
        interval=float(getattr(args, "watch_interval", 2.0)),
        max_cycles=int(getattr(args, "max_cycles", 1)),
        workers=min(args.workers, 256),
        hash_cache=getattr(args, "hash_cache", None),
        on_error=report,
        **selection,
    )


def run_git_lfs_command(client: Any, args: Namespace) -> dict[str, Any]:
    """Print the Git LFS configuration snippet or run one LFS transfer session."""
    from gofile_tool.integrations.git_lfs import git_lfs_config_snippet, run_git_lfs_agent

    folder_id = args.folder_id or args.target
    if not folder_id:
        raise GofileError("INVALID_INPUT", "git-lfs requires FOLDER_ID target (or --folder-id)")
    mode = getattr(args, "lfs_mode", "config")
    if mode == "config":
        return git_lfs_config_snippet(folder_id)
    stats = run_git_lfs_agent(lambda: client, folder_id, sys.stdin, sys.stdout)
    return {"ok": stats["errors"] == 0, **stats}
