"""Pack inspection, archive extraction, and repository backup handlers."""

from argparse import Namespace
from typing import Any, Optional

from gofile_tool.errors import GofileError

from .security import _env_secret


def run_pack_inspect_command(
    client: Any, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Inspect a remote pack manifest without downloading its payload."""
    from gofile_tool.transfers.pack import pack_inspect

    return pack_inspect(
        client,
        args.target,
        password=password,
        verify_pubkey=getattr(args, "verify_pubkey", None),
    )


def run_pack_heal_command(client: Any, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    """Plan and repair the missing shards of a remote pack (client-side; no API heal exists)."""
    from gofile_tool.transfers.pack import pack_heal

    return pack_heal(
        client,
        args.target,
        password=password,
        verify_pubkey=getattr(args, "verify_pubkey", None),
        source=getattr(args, "source", "auto"),
        source_file=getattr(args, "source_file", None),
        dry_run=bool(getattr(args, "dry_run", False)),
        yes=bool(getattr(args, "yes", False)),
        verify=not bool(getattr(args, "no_verify", False)),
        workers=getattr(args, "workers", 4),
    )


def run_archive_extract_command(
    client: Any, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Extract one indexed member of a remote archive to the output directory."""
    from gofile_tool.transfers.archive import archive_extract_member

    member = getattr(args, "member", None) or getattr(args, "file_name", None)
    if not member:
        raise GofileError("INVALID_INPUT", "archive-extract requires --member RELATIVE_PATH")
    return archive_extract_member(client, args.target, member, args.out, password=password)


def run_repo_command(client: Any, args: Namespace, selection: dict[str, Any]) -> dict[str, Any]:
    """Run one repository action: `init`, `backup`, `snapshots`, `restore`, or `check`."""
    from gofile_tool.transfers.repo import (
        repo_backup,
        repo_check,
        repo_init,
        repo_restore,
        repo_snapshots,
    )

    action = getattr(args, "repo_action", None) or "snapshots"
    folder_id = args.folder_id or args.target
    if not folder_id:
        raise GofileError("INVALID_INPUT", "repo requires --folder-id FOLDER_ID (or TARGET)")
    passphrase = _env_secret(getattr(args, "key_env", None), "--key-env")
    sign_priv = _env_secret(getattr(args, "sign_key_env", None), "--sign-key-env")

    if action == "init":
        return repo_init(client, folder_id, encrypted=bool(passphrase))
    if action == "backup":
        if not args.target or not args.folder_id:
            raise GofileError(
                "INVALID_INPUT", "repo backup requires SOURCE_DIR target and --folder-id FOLDER_ID"
            )
        return repo_backup(
            client,
            args.target,
            args.folder_id,
            tag=getattr(args, "tag", "") or "",
            passphrase=passphrase,
            sign_private_key=sign_priv,
            workers=min(args.workers, 128),
            **selection,
        )
    if action == "snapshots":
        return repo_snapshots(client, folder_id, passphrase=passphrase)
    if action == "restore":
        snap_id = getattr(args, "snapshot_id", None) or "latest"
        return repo_restore(
            client,
            folder_id,
            snap_id,
            args.out,
            passphrase=passphrase,
            verify_pubkey=getattr(args, "verify_pubkey", None),
            workers=min(args.workers, 128),
        )
    if action == "check":
        prune = bool(getattr(args, "prune", False))
        if prune and not args.yes:
            raise GofileError(
                "INVALID_INPUT", "repo --prune deletes orphan chunks and requires --yes"
            )
        return repo_check(client, folder_id, prune=prune, passphrase=passphrase)
    raise GofileError("INVALID_INPUT", f"Unsupported repo action: {action!r}")
