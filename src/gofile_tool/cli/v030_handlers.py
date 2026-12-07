"""CLI execution handlers for v0.3.0 subsystems (`repo`, `serve`, `lifecycle`, `watch`,
`git-lfs`, `pack-inspect`, `archive-extract`, `keygen`, `sign`, `verify-sig`, `tui`).
"""

import contextlib
import json
import os
import sys
import tempfile
from argparse import Namespace
from pathlib import Path
from typing import Any, Optional

from gofile_tool.errors import GofileError


def _atomic_write_json(path: Path, payload: Any, *, overwrite: bool) -> None:
    """Write JSON through an owner-only temporary file and atomic publication.

    Private keys must never inherit a loose mode from an older destination.  The
    temporary file is created in the destination directory, forced to 0600,
    fsynced, then published with no-clobber hard-link semantics or os.replace.
    """
    dst = Path(os.path.abspath(path.expanduser()))
    if dst.is_symlink():
        raise GofileError("UNSAFE_PATH", f"Refusing to replace a symbolic link: {dst}")
    if dst.exists() and not overwrite:
        raise GofileError("COLLISION", f"Output file already exists: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    tmp = Path(temporary)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(tmp, dst)
        else:
            try:
                os.link(tmp, dst, follow_symlinks=False)
            except FileExistsError:
                raise GofileError("COLLISION", f"Output file already exists: {dst}") from None
            tmp.unlink()
        if os.name == "posix":
            dir_fd = os.open(dst.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def _env_secret(env_name: Optional[str], flag_label: str) -> Optional[str]:
    if not env_name:
        return None
    val = os.environ.get(env_name)
    if not val or not val.strip():
        raise GofileError(
            "INVALID_INPUT", f"{flag_label} {env_name} is not set or empty in environment"
        )
    return val.strip()


def run_keygen_command(args: Namespace) -> dict[str, Any]:
    """Generate an `x25519` encryption keypair or `ed25519` signing keypair."""
    alg = getattr(args, "key_type", "x25519")
    if alg == "ed25519":
        from gofile_tool.transfers.signing import generate_ed25519_keypair

        kp = generate_ed25519_keypair()
    else:
        from gofile_tool.transfers.crypto import generate_x25519_keypair

        kp = generate_x25519_keypair()
    if args.out and args.out != ".":
        dst = Path(os.path.abspath(Path(args.out).expanduser()))
        force = bool(getattr(args, "force", False))
        if dst.exists() and not force:
            raise GofileError("COLLISION", f"Key output file already exists: {dst}")
        _atomic_write_json(dst, kp, overwrite=force)
        return {
            "ok": True,
            "algorithm": kp["algorithm"],
            "public_key": kp["public_key"],
            "saved_to": str(dst),
        }
    return {"ok": True, **kp}


def run_sign_command(args: Namespace) -> dict[str, Any]:
    """Sign a JSON manifest file in place (or to `-o`) with an Ed25519 private key."""
    from gofile_tool.transfers.signing import sign_manifest

    priv = _env_secret(getattr(args, "sign_key_env", None), "--sign-key-env")
    if not priv:
        raise GofileError("INVALID_INPUT", "sign requires --sign-key-env ENV_VAR")
    src = Path(args.target).resolve()
    if not src.is_file():
        raise GofileError("NOT_FOUND", f"Manifest file not found: {src}")
    payload = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise GofileError("SCHEMA_ERROR", "Manifest root must be a JSON object")
    signed = sign_manifest(payload, priv)
    dst = Path(args.out).resolve() if args.out and args.out != "." else src
    # In-place signing is the default; a separate -o target must never clobber an
    # existing file unless the operator opts in with --force (same rule as keygen).
    if dst != src and dst.exists() and not bool(getattr(args, "force", False)):
        raise GofileError(
            "COLLISION", f"Signed manifest output already exists: {dst}; pass --force to replace it"
        )
    dst.write_text(json.dumps(signed, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "path": str(dst),
        "public_key": signed["gft_signature"]["public_key"],
    }


def run_verify_sig_command(args: Namespace) -> dict[str, Any]:
    """Verify an Ed25519-signed JSON manifest file against `--verify-pubkey`."""
    from gofile_tool.transfers.signing import verify_manifest

    pub = getattr(args, "verify_pubkey", None)
    if not pub:
        raise GofileError("INVALID_INPUT", "verify-sig requires --verify-pubkey HEX")
    src = Path(args.target).resolve()
    if not src.is_file():
        raise GofileError("NOT_FOUND", f"Manifest file not found: {src}")
    payload = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise GofileError("SCHEMA_ERROR", "Manifest root must be a JSON object")
    res = verify_manifest(payload, pub)
    return {"ok": True, "path": str(src), **res}


def run_pack_inspect_command(
    client: Any, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    from gofile_tool.transfers.pack import pack_inspect

    return pack_inspect(
        client,
        args.target,
        password=password,
        verify_pubkey=getattr(args, "verify_pubkey", None),
    )


def run_archive_extract_command(
    client: Any, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    from gofile_tool.transfers.archive import archive_extract_member

    member = getattr(args, "member", None) or getattr(args, "file_name", None)
    if not member:
        raise GofileError("INVALID_INPUT", "archive-extract requires --member RELATIVE_PATH")
    return archive_extract_member(client, args.target, member, args.out, password=password)


def run_repo_command(client: Any, args: Namespace, selection: dict[str, Any]) -> dict[str, Any]:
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


def run_lifecycle_command(client: Any, args: Namespace) -> dict[str, Any]:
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
    from gofile_tool.jobs.watcher import watch_directory

    if not args.folder_id:
        raise GofileError("INVALID_INPUT", "watch requires --folder-id FOLDER_ID")

    def report(exc: Exception) -> None:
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
    from gofile_tool.integrations.git_lfs import git_lfs_config_snippet, run_git_lfs_agent

    folder_id = args.folder_id or args.target
    if not folder_id:
        raise GofileError("INVALID_INPUT", "git-lfs requires FOLDER_ID target (or --folder-id)")
    mode = getattr(args, "lfs_mode", "config")
    if mode == "config":
        return git_lfs_config_snippet(folder_id)
    stats = run_git_lfs_agent(lambda: client, folder_id, sys.stdin, sys.stdout)
    return {"ok": stats["errors"] == 0, **stats}


def run_serve_command(client: Any, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    from gofile_tool.gateways import (
        create_http_gateway,
        create_s3_gateway,
        create_webdav_gateway,
    )

    proto = getattr(args, "protocol", "http")
    host = getattr(args, "bind_host", "127.0.0.1")
    port = int(getattr(args, "port", 8080))
    auth_secret = _env_secret(getattr(args, "gateway_auth_env", None), "--gateway-auth-env")
    passphrase = _env_secret(getattr(args, "key_env", None), "--key-env")
    priv_key = _env_secret(getattr(args, "identity_key_env", None), "--identity-key-env")

    if proto == "http":
        srv = create_http_gateway(
            client,
            args.target,
            host=host,
            port=port,
            password=password,
            passphrase=passphrase,
            private_key=priv_key,
            auth_secret=auth_secret,
        )
    elif proto == "webdav":
        srv = create_webdav_gateway(
            client,
            args.target,
            host=host,
            port=port,
            auth_secret=auth_secret,
        )
    else:
        access_key = auth_secret
        secret_key: Optional[str] = None
        if auth_secret and ":" in auth_secret:
            access_key, _, secret_key = auth_secret.partition(":")
        srv = create_s3_gateway(
            client,
            args.target,
            bucket_name=getattr(args, "bucket", "gofile"),
            host=host,
            port=port,
            access_key=access_key,
            secret_key=secret_key or None,
        )
    raw_host = srv.server_address[0]
    bound_host = raw_host.decode("ascii") if isinstance(raw_host, bytes) else str(raw_host)
    bound_port = int(srv.server_address[1])
    endpoint = f"http://{bound_host}:{bound_port}"
    try:
        max_req = int(getattr(args, "serve_requests", 0))
        if max_req < 0:
            return {"ok": True, "protocol": proto, "endpoint": endpoint, "dry_run": True}
        if max_req > 0:
            for _ in range(max_req):
                srv.handle_request()
            return {"ok": True, "protocol": proto, "endpoint": endpoint, "served_requests": max_req}
        srv.serve_forever()
        return {"ok": True, "protocol": proto, "endpoint": endpoint}
    finally:
        srv.server_close()


def run_tui_command(client: Any, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    from gofile_tool.cli.tui import (
        collect_tui_snapshot,
        render_tui_snapshot,
        run_interactive_tui,
    )

    if args.json or getattr(args, "once", False) or not sys.stdin.isatty():
        snap = collect_tui_snapshot(
            client,
            local_dir=args.out,
            remote_target=args.target,
            password=password,
        )
        if not args.json and getattr(args, "format", "auto") != "json":
            snap["rendered"] = render_tui_snapshot(snap, no_color=bool(args.no_color))
        return snap
    return run_interactive_tui(
        client,
        local_dir=args.out,
        remote_target=args.target,
        password=password,
        no_color=bool(args.no_color),
    )
