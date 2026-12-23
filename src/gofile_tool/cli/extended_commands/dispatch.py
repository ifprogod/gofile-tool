"""Extended-command dispatch and result shaping."""

import os
import sys
from argparse import Namespace
from typing import Any, Optional, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import clean_idle_locks

from .handlers import (
    _download_batch,
    _list_contents,
    _manage_content,
    _optional_passphrase,
    _run_crypto,
    _run_sync,
    _verify_file,
)
from .schema import _ExtendedClient, _load_schema, selection_options


def _cmd_quota(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `quota` to its focused handler."""
    from gofile_tool.api.quota import compute_pool_quota, compute_quota

    pool_tokens = getattr(args, "pool_tokens", None)
    if pool_tokens:
        from gofile_tool.client import Gofile

        return compute_pool_quota(
            lambda tok: Gofile(
                token=tok,
                proxy=getattr(client, "proxy", None),
                timeout=getattr(client, "timeout", 30),
                retries=getattr(client, "retries", 2),
                deadline=getattr(client, "deadline", 300),
                auth_mode=getattr(client, "auth_mode", "auto"),
            ),
            list(pool_tokens),
        )
    return compute_quota(client)


def _cmd_job_reconcile(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `job-reconcile` to its focused handler."""
    from gofile_tool.jobs.reconcile import reconcile_upload_job

    if not args.job_dir:
        raise GofileError("INVALID_INPUT", "job-reconcile requires --job-dir DIRECTORY")
    return reconcile_upload_job(cast(Any, client), args.job_dir, apply=args.apply)


def _cmd_pack_upload(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `pack-upload` to its focused handler."""
    from gofile_tool.policy import (
        assert_bytes_planned,
        assert_path_bytes_planned,
        planned_bytes_cap,
    )
    from gofile_tool.transfers.pack import pack_extra_bytes, pack_upload
    from gofile_tool.transfers.upload_plan import plan_upload

    policy_file = getattr(args, "policy", None)
    assert_path_bytes_planned(args.target, policy_file, recursive=True)
    parity_shards = int(getattr(args, "parity_shards", 0) or 0)
    if parity_shards and planned_bytes_cap(policy_file) is not None:
        # Parity shards are padded to the chunk size: a small source can
        # upload many times its own bytes, so budget the generated payload.
        pack_plan = plan_upload(args.target, recursive=True)
        assert_bytes_planned(
            int(pack_plan.get("total_bytes") or 0)
            + pack_extra_bytes(
                int(pack_plan.get("total_bytes") or 0),
                int(args.chunk_size),
                parity_shards,
            ),
            policy_file,
        )
    pu_extra: dict[str, Any] = {}
    if parity_shards:
        pu_extra["parity_shards"] = parity_shards
    compression = getattr(args, "compression", "auto")
    if compression != "auto":
        pu_extra["compression"] = compression
    sign_env = getattr(args, "sign_key_env", None)
    if sign_env:
        if not os.environ.get(sign_env):
            raise GofileError(
                "INVALID_INPUT", f"--sign-key-env {sign_env} is not set in environment"
            )
        pu_extra["sign_private_key"] = os.environ[sign_env]
    return pack_upload(
        client,
        args.target,
        folder_id=args.folder_id,
        chunk_size=args.chunk_size,
        workers=min(args.workers, 256),
        public=args.public,
        resume=not getattr(args, "no_resume", False),
        **pu_extra,
    )


def _cmd_pack_download(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch `pack-download` to its focused handler."""
    from gofile_tool.transfers.pack import pack_download

    pd_extra: dict[str, Any] = {}
    if getattr(args, "direct_unpack", False):
        pd_extra["direct_unpack"] = True
    if getattr(args, "verify_pubkey", None):
        pd_extra["verify_pubkey"] = args.verify_pubkey
    return pack_download(
        client,
        args.target,
        args.out,
        workers=args.workers,
        segments=getattr(args, "segments", 1),
        password=password,
        **pd_extra,
    )


def _cmd_archive_upload(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `archive-upload` to its focused handler."""
    from gofile_tool.policy import assert_path_bytes_planned
    from gofile_tool.transfers.archive import archive_upload

    assert_path_bytes_planned(
        args.target,
        getattr(args, "policy", None),
        recursive=True,
        selection=selection_options(args),
    )
    if not getattr(client, "token", None) and not args.export_token:
        raise GofileError(
            "INVALID_INPUT",
            "Guest archive-upload requires --export-token FILE to preserve management credentials",
        )
    au_extra: dict[str, Any] = {}
    comp = getattr(args, "archive_compression", "gzip")
    if comp != "gzip":
        au_extra["compression"] = comp
        if (
            comp == "none"
            and not getattr(args, "key_env", None)
            and not getattr(args, "recipient_pubkey", None)
        ):
            au_extra["with_index"] = True
    if getattr(args, "kdf", "pbkdf2") != "pbkdf2":
        au_extra["kdf"] = args.kdf
    if getattr(args, "recipient_pubkey", None):
        au_extra["recipient_pubkey"] = args.recipient_pubkey
    return archive_upload(
        client,
        args.target,
        folder_id=args.folder_id,
        archive_name=getattr(args, "name", None),
        passphrase=_optional_passphrase(args),
        chunk_size=None,
        workers=min(args.workers, 256),
        public=args.public,
        policy_file=getattr(args, "policy", None),
        **au_extra,
        **selection_options(args),
    )


def _cmd_archive_download(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch `archive-download` to its focused handler."""
    from gofile_tool.transfers.archive import archive_download

    ad_extra: dict[str, Any] = {}
    id_env = getattr(args, "identity_key_env", None)
    if id_env:
        if not os.environ.get(id_env):
            raise GofileError(
                "INVALID_INPUT", f"--identity-key-env {id_env} is not set in environment"
            )
        ad_extra["private_key"] = os.environ[id_env]
    return archive_download(
        client,
        args.target,
        args.out,
        passphrase=_optional_passphrase(args),
        password=password,
        workers=args.workers,
        segments=getattr(args, "segments", 1),
        overwrite=bool(getattr(args, "overwrite", False)),
        **ad_extra,
    )


def _cmd_stream_upload(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `stream-upload` to its focused handler."""
    from gofile_tool.policy import assert_path_bytes_planned, planned_bytes_cap
    from gofile_tool.transfers.stream_io import stream_upload

    stream_name = getattr(args, "name", None) or (
        args.target if args.target and args.target != "-" else None
    )
    if not stream_name:
        raise GofileError("INVALID_INPUT", "stream-upload requires --name FILENAME")
    # Byte-budget preflight: a file target is measurable, stdin is not — with a
    # cap configured the unverifiable stream must fail closed, not slip through.
    # The condition mirrors the file-reading branch below.
    if planned_bytes_cap(getattr(args, "policy", None)) is not None:
        if args.target and args.target != "-" and getattr(args, "name", None):
            assert_path_bytes_planned(args.target, getattr(args, "policy", None), recursive=False)
        else:
            raise GofileError(
                "POLICY_DENIED",
                "stream-upload from stdin cannot be verified against "
                "max_bytes_per_run; pass a file target or relax the policy",
            )
    if not getattr(client, "token", None) and not args.export_token:
        raise GofileError(
            "INVALID_INPUT",
            "Guest stream-upload requires --export-token FILE to preserve management credentials",
        )
    if args.target and args.target != "-" and getattr(args, "name", None):
        with open(args.target, "rb") as src_fh:
            return stream_upload(
                client,
                src_fh,
                stream_name,
                folder_id=args.folder_id,
                public=args.public,
            )
    return stream_upload(
        client,
        sys.stdin.buffer,
        stream_name,
        folder_id=args.folder_id,
        public=args.public,
    )


def _cmd_stream_download(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch `stream-download` to its focused handler."""
    from gofile_tool.transfers.stream_io import stream_download

    file_pick = getattr(args, "file_name", None)
    if args.out not in (".", "-"):
        with open(args.out, "xb") as out_fh:
            return stream_download(
                client,
                args.target,
                out_fh,
                file_name=file_pick,
                password=password,
                verify=not args.no_verify,
            )
    return stream_download(
        client,
        args.target,
        sys.stdout.buffer,
        file_name=file_pick,
        password=password,
        verify=not args.no_verify,
    )


def _cmd_dedup(client: _ExtendedClient, args: Namespace) -> dict[str, Any]:
    """Dispatch `dedup` to its focused handler."""
    from gofile_tool.api.dedup import dedup_folder

    if args.apply and not args.yes:
        raise GofileError(
            "INVALID_INPUT",
            "dedup --apply deletes duplicate remote files and requires --yes",
        )
    return dedup_folder(
        client,
        args.target,
        recursive=bool(args.recursive),
        same_name=bool(getattr(args, "same_name", False)),
        apply=bool(args.apply),
    )


def _cmd_clone(client: _ExtendedClient, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    """Dispatch `clone` to its focused handler."""
    from gofile_tool.api.dedup import clone_content

    if not args.destination:
        raise GofileError("INVALID_INPUT", "clone requires --destination FOLDER_ID")
    return clone_content(client, args.target, args.destination, password=password)


def _run_command_handler(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch the command-handler group (keygen..tui)."""
    from gofile_tool.cli import command_handlers as h

    if args.cmd == "keygen":
        return h.run_keygen_command(args)
    if args.cmd == "sign":
        return h.run_sign_command(args)
    if args.cmd == "verify-sig":
        return h.run_verify_sig_command(args)
    if args.cmd == "pack-inspect":
        return h.run_pack_inspect_command(client, args, password)
    if args.cmd == "pack-heal":
        return h.run_pack_heal_command(client, args, password)
    if args.cmd == "archive-extract":
        return h.run_archive_extract_command(client, args, password)
    if args.cmd == "repo":
        return h.run_repo_command(client, args, dict(selection_options(args)))
    if args.cmd == "lifecycle":
        return h.run_lifecycle_command(client, args)
    if args.cmd == "watch":
        return h.run_watch_command(client, args, dict(selection_options(args)))
    if args.cmd == "git-lfs":
        return h.run_git_lfs_command(client, args)
    if args.cmd == "serve":
        return h.run_serve_command(client, args, password)
    return h.run_tui_command(client, args, password)


def execute_extended(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch extended commands to focused handlers."""
    if args.cmd == "schema":
        return _load_schema()
    if args.cmd == "verify":
        return _verify_file(args)
    if args.cmd == "clean-locks":
        return clean_idle_locks(args.target, apply=bool(getattr(args, "apply", False)))
    if args.cmd in ("encrypt", "decrypt"):
        return _run_crypto(args)
    from gofile_tool.cli.expansion_handlers import dispatch_network

    handled = dispatch_network(client, args)
    if handled is not None:
        return handled
    if args.cmd == "quota":
        return _cmd_quota(client, args)
    if args.cmd == "job-reconcile":
        return _cmd_job_reconcile(client, args)
    if args.cmd == "sync":
        return _run_sync(client, args, password)
    if args.cmd == "pack-upload":
        return _cmd_pack_upload(client, args)
    if args.cmd == "pack-download":
        return _cmd_pack_download(client, args, password)
    if args.cmd == "archive-upload":
        return _cmd_archive_upload(client, args)
    if args.cmd == "archive-download":
        return _cmd_archive_download(client, args, password)
    if args.cmd == "stream-upload":
        return _cmd_stream_upload(client, args)
    if args.cmd == "stream-download":
        return _cmd_stream_download(client, args, password)
    if args.cmd == "dedup":
        return _cmd_dedup(client, args)
    if args.cmd == "clone":
        return _cmd_clone(client, args, password)
    if args.cmd in (
        "keygen",
        "sign",
        "verify-sig",
        "pack-inspect",
        "pack-heal",
        "archive-extract",
        "repo",
        "lifecycle",
        "watch",
        "git-lfs",
        "serve",
        "tui",
    ):
        return _run_command_handler(client, args, password)
    if args.cmd in ("tree", "links"):
        return _list_contents(client, args, password)
    if args.cmd == "batch":
        return _download_batch(client, args, password)
    return _manage_content(client, args, password)
