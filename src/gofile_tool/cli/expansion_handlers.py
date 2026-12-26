"""CLI handlers for the backup, storage, envelope, Web UI, and control-plane commands."""

from __future__ import annotations

import os
import sys
import threading
from argparse import Namespace
from pathlib import Path
from typing import Any

from gofile_tool.errors import GofileError


def _job_path(args: Namespace) -> Path:
    if not args.target:
        raise GofileError("INVALID_INPUT", f"{args.cmd} requires a job spec or audit path")
    return Path(args.target)


def run_backup_job_command(client: Any, args: Namespace) -> dict[str, Any]:
    """Run the backup job described by the target job spec."""
    from gofile_tool.jobs.backup_spec import load_job_spec, run_backup_job

    job = load_job_spec(_job_path(args))
    return run_backup_job(client, job)


def run_backup_drill_command(client: Any, args: Namespace) -> dict[str, Any]:
    """Restore the backup job into a work directory to prove it can be recovered."""
    from gofile_tool.jobs.backup_spec import load_job_spec, run_restore_drill

    job = load_job_spec(_job_path(args))
    if args.out in (".", ""):
        raise GofileError("INVALID_INPUT", "backup-drill requires -o/--out work directory")
    return run_restore_drill(client, job, args.out)


def run_schedule_command(client: Any, args: Namespace) -> dict[str, Any]:
    """Run a scheduled backup job once or until its cycle limit is reached."""
    from gofile_tool.jobs.backup_spec import load_job_spec, run_backup_job
    from gofile_tool.jobs.scheduler import Scheduler

    job = load_job_spec(_job_path(args))
    if not job.schedule:
        raise GofileError("INVALID_INPUT", f"Backup job {job.name!r} has no schedule")
    scheduler = Scheduler()
    scheduler.add(job.name, job.schedule, lambda: run_backup_job(client, job))
    if args.once or args.max_cycles == 1:
        results = scheduler.run_pending()
        return {"ok": True, "job": job.name, "runs": len(results), "results": results}
    stop_event = threading.Event()
    iterations = scheduler.run_forever(
        stop_event,
        poll_seconds=max(0.05, float(args.watch_interval)),
        max_iterations=None if args.max_cycles == 0 else args.max_cycles,
    )
    return {"ok": True, "job": job.name, "iterations": iterations}


def run_plugin_list_command(args: Namespace) -> dict[str, Any]:
    """Return the plugin API version and every registered plugin, built-ins included."""
    from gofile_tool.plugins.builtins import BUILTIN_MANIFESTS
    from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, default_registry

    registry = default_registry()
    registry.discover()  # entry-point group `gofile_tool.plugins` (fail-closed)
    for manifest in BUILTIN_MANIFESTS:
        if not any(item.name == manifest.name for item in registry.manifests(manifest.kind)):
            registry.register(manifest, skip_identical=True)
    return {
        "ok": True,
        "api_version": PLUGIN_API_VERSION,
        "plugins": [
            {"name": item.name, "kind": item.kind, "version": item.version, "api": item.api_version}
            for item in registry.manifests()
        ],
    }


def run_controlplane_user_add_command(args: Namespace) -> dict[str, Any]:
    """Create a control-plane principal and return its one-time token."""
    from gofile_tool.controlplane import ROLES, ControlPlane

    if not args.target:
        raise GofileError("INVALID_INPUT", "controlplane-user-add requires a subject")
    if args.role not in ROLES:
        raise GofileError("INVALID_INPUT", f"Unknown role {args.role!r}; choose {sorted(ROLES)}")
    audit_path = args.audit_log or ".gft-controlplane-audit.jsonl"
    from gofile_tool.controlplane.audit import load_audit_signing_key

    # Load the signing key at append time (under the writer lock) instead of
    # once at construction: a concurrent key rotation must not leave this
    # command signing with the replaced key.
    plane = ControlPlane(audit_path, audit_signing_key_loader=load_audit_signing_key)
    return plane.add_principal(args.target, args.role)


def run_audit_verify_command(args: Namespace) -> dict[str, Any]:
    """Verify an audit hash chain and fail the command when it is broken."""
    from gofile_tool.controlplane import AuditLog

    if not args.target:
        raise GofileError("INVALID_INPUT", "audit-verify requires an audit JSONL path")
    result = AuditLog(args.target).verify(
        pubkey_hex=getattr(args, "verify_pubkey", None),
        strict=bool(getattr(args, "strict", False)),
    )
    if not result.get("ok", False):
        # A broken chain must fail the command, not just report ok=false with exit 0.
        raise GofileError(
            "INTEGRITY_ERROR",
            "Audit hash chain is broken at record {index} ({reason}); "
            "{count} record(s) verified".format(
                index=result.get("broken_at"),
                reason=result.get("reason", "unknown"),
                count=result.get("records", 0),
            ),
        )
    return result


def _envelope_output(args: Namespace, suffix: str) -> Path:
    if args.out not in (".", "", None):
        return Path(args.out)
    if not args.target:
        raise GofileError("INVALID_INPUT", f"{args.cmd} requires an input file")
    return Path(str(args.target) + suffix)


def _envelope_recipients(args: Namespace) -> tuple[list[str], list[str]]:
    passphrases: list[str] = []
    for env_name in getattr(args, "passphrase_env", None) or []:
        value = os.environ.get(env_name)
        if not value:
            raise GofileError(
                "INVALID_INPUT", f"Passphrase environment variable {env_name} is empty"
            )
        passphrases.append(value)
    if args.key_env:
        value = os.environ.get(args.key_env)
        if not value:
            raise GofileError("INVALID_INPUT", f"--key-env {args.key_env} is empty")
        passphrases.append(value)
    recipients = list(getattr(args, "recipient", None) or [])
    if getattr(args, "recipient_pubkey", None):
        recipients.append(args.recipient_pubkey)
    if not passphrases and not recipients:
        raise GofileError(
            "INVALID_INPUT",
            "Provide --key-env ENV, --passphrase-env ENV (repeatable), or --recipient HEX",
        )
    return passphrases, recipients


def run_envelope_encrypt_command(args: Namespace) -> dict[str, Any]:
    """Encrypt one file into a `GFTENC03` envelope."""
    from gofile_tool.transfers.envelope import encrypt_file

    if not args.target:
        raise GofileError("INVALID_INPUT", "envelope-encrypt requires an input file")
    passphrases, recipients = _envelope_recipients(args)
    return encrypt_file(
        args.target,
        _envelope_output(args, ".gftenc03"),
        passphrases=passphrases,
        recipient_pubkeys=recipients,
        kdf=args.kdf,
    )


def run_envelope_decrypt_command(args: Namespace) -> dict[str, Any]:
    """Decrypt one `GFTENC03` envelope with a passphrase or a private key."""
    from gofile_tool.transfers.envelope import decrypt_file

    if not args.target:
        raise GofileError("INVALID_INPUT", "envelope-decrypt requires an input file")
    passphrase = None
    private_key = None
    if args.key_env:
        passphrase = os.environ.get(args.key_env)
        if not passphrase:
            raise GofileError("INVALID_INPUT", f"--key-env {args.key_env} is empty")
    if args.identity_key_env:
        private_key = os.environ.get(args.identity_key_env)
        if not private_key:
            raise GofileError(
                "INVALID_INPUT", f"--identity-key-env {args.identity_key_env} is empty"
            )
    if not passphrase and not private_key:
        raise GofileError(
            "INVALID_INPUT", "envelope-decrypt requires --key-env or --identity-key-env"
        )
    return decrypt_file(
        args.target,
        _envelope_output(args, ".plain"),
        passphrase=passphrase,
        private_key=private_key,
    )


def run_webui_command(args: Namespace) -> dict[str, Any]:
    """Serve the local web console, or bind and release it once with `--once`."""
    from gofile_tool.observability import Metrics
    from gofile_tool.webui import WebUIServer, WebUIState

    token = os.environ.get("GFT_WEB_TOKEN") or None
    state = WebUIState(Metrics(), token=token, journal_root=getattr(args, "root", "."))
    server = WebUIServer(
        state,
        host=args.bind_host,
        port=args.port,
        allow_remote=bool(getattr(args, "allow_remote", False)),
    )
    if args.once:
        server.start()
        url = server.url()
        server.stop()
        return {"ok": True, "url": url, "bound": True, "serving": False}
    print(f"gofile-tool web console: {server.url()}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.stop()
    return {"ok": True, "serving": False}


def run_cache_command(args: Namespace) -> dict[str, Any]:
    """Dispatch the local `cache` command: usage stats or a full purge."""
    from gofile_tool.cache import BlobStore

    action = args.target or "stats"
    if action not in ("stats", "purge"):
        raise GofileError("INVALID_INPUT", "cache takes ACTION `stats` or `purge`")
    with BlobStore() as store:
        if action == "purge":
            return {"purge": store.purge()}
        return {"cache": store.stats()}


def run_dedup_against_cache(args: Namespace) -> dict[str, Any]:
    """Hash local PATHs and report which of them already exist in the blob cache."""
    import hashlib

    from gofile_tool.cache import BlobStore

    targets = [t for t in str(args.target or "").split(",") if t]
    if not targets:
        raise GofileError("INVALID_INPUT", "dedup --against-cache requires at least one PATH")
    entries = []
    matched = 0
    with BlobStore() as store:
        for raw in targets:
            path = Path(raw)
            if path.is_symlink() or not path.is_file():
                raise GofileError("INVALID_INPUT", f"Not a regular file: {raw}")
            digest = hashlib.sha256()
            with open(path, "rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            sha = digest.hexdigest()
            hit = store.has_blob(sha)
            matched += int(hit)
            entries.append(
                {"file": str(path), "size": path.stat().st_size, "sha256": sha, "in_cache": hit}
            )
    return {"files": entries, "total": len(entries), "matched": matched}


def dispatch_local(args: Namespace) -> dict[str, Any] | None:
    """Run commands that must not construct a Gofile API client."""
    if args.cmd in ("link-info", "update-check"):
        from gofile_tool.cli.link_and_update import run_link_and_update

        return run_link_and_update(args)
    if args.cmd in ("version", "env", "support-bundle"):
        from gofile_tool.cli.introspection import run_introspection

        return run_introspection(args)
    if args.cmd == "cache":
        return run_cache_command(args)
    if args.cmd == "dedup" and getattr(args, "against_cache", False):
        return run_dedup_against_cache(args)
    if args.cmd == "clean-locks":
        from gofile_tool.filesystem.store import clean_idle_locks

        return clean_idle_locks(args.target, apply=bool(args.apply))
    if args.cmd == "history":
        from gofile_tool.jobs.history_cli import run_history_command

        return run_history_command(args)
    if args.cmd == "cleanup":
        from gofile_tool.jobs.temp_downloads.cleanup import cleanup_all

        return cleanup_all(
            args.target,
            apply=bool(getattr(args, "apply", False)),
            older_than=float(getattr(args, "older_than", 86400)),
            resume_older_than=float(getattr(args, "resume_older_than", 2592000)),
        )
    if args.cmd == "daemon":
        from gofile_tool.jobs.daemon import run_daemon_command

        return run_daemon_command(args)
    if args.cmd == "schedule-recipe":
        from gofile_tool.cli.schedule_recipes import render_recipe

        return render_recipe(
            args.target,
            platform=args.platform,
            every=args.every,
            at=args.at,
            unit_name=args.unit_name,
            folder_id=args.folder_id,
            local_dir=args.local_dir,
            config_file=getattr(args, "config_file", None),
        )
    if args.cmd == "plugin-list":
        return run_plugin_list_command(args)
    if args.cmd == "controlplane-user-add":
        return run_controlplane_user_add_command(args)
    if args.cmd == "audit-verify":
        return run_audit_verify_command(args)
    if args.cmd == "envelope-encrypt":
        return run_envelope_encrypt_command(args)
    if args.cmd == "envelope-decrypt":
        return run_envelope_decrypt_command(args)
    if args.cmd == "webui":
        return run_webui_command(args)
    return None


def dispatch_network(client: Any, args: Namespace) -> dict[str, Any] | None:
    """Run expansion commands that operate on Gofile through the existing client."""
    if args.cmd == "backup-run":
        return run_backup_job_command(client, args)
    if args.cmd == "backup-drill":
        return run_backup_drill_command(client, args)
    if args.cmd == "schedule":
        return run_schedule_command(client, args)
    return None
