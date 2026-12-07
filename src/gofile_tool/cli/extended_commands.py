"""Provide composable handlers for batch, sync, pack, crypto, reconcile, and management commands."""

import hashlib
import json
import os
import sys
from argparse import Namespace
from importlib.resources import files
from pathlib import Path
from typing import Any, Optional, Protocol, TextIO, TypedDict, Union, cast

from gofile_tool.api.management import OPERATIONS
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import clean_idle_locks
from gofile_tool.transfers.planning import select_files

COMMANDS = [
    "tree",
    "links",
    "batch",
    "verify",
    "schema",
    "quota",
    "job-reconcile",
    "clean-locks",
    "sync",
    "pack-upload",
    "pack-download",
    "archive-upload",
    "archive-download",
    "stream-upload",
    "stream-download",
    "encrypt",
    "decrypt",
    "dedup",
    "clone",
    "pack-inspect",
    "archive-extract",
    "repo",
    "serve",
    "lifecycle",
    "watch",
    "git-lfs",
    "keygen",
    "sign",
    "verify-sig",
    "tui",
    "backup-run",
    "backup-drill",
    "schedule",
    "plugin-list",
    "controlplane-user-add",
    "audit-verify",
    "envelope-encrypt",
    "envelope-decrypt",
    "webui",
    *OPERATIONS,
]
NO_TARGET = {
    "schema",
    "account",
    "servers",
    "empty-recycle",
    "quota",
    "job-reconcile",
    "clean-locks",
    "stream-upload",
    "keygen",
    "tui",
    "repo",
    "git-lfs",
    "backup-run",
    "backup-drill",
    "schedule",
    "plugin-list",
    "controlplane-user-add",
    "audit-verify",
    "envelope-encrypt",
    "envelope-decrypt",
    "webui",
}
MAX_BATCH_TARGETS = 1_000_000


class _Selection(TypedDict):
    include: Optional[str]
    exclude: Optional[str]
    min_size: int
    max_size: Optional[int]
    max_files: int


class _ExtendedClient(Protocol):
    def walk(self, code: str, *, password: Optional[str]) -> list[dict[str, Any]]: ...

    def download(
        self,
        code: str,
        outdir: Path,
        *,
        workers: int,
        verify: bool,
        password: Optional[str],
        dry_run: bool,
        include: Optional[str],
        exclude: Optional[str],
        min_size: int,
        max_size: Optional[int],
        max_files: int,
        refresh_links: bool = False,
        **kwargs: Any,
    ) -> list[dict[str, Any]]: ...

    def manage(
        self,
        action: str,
        target: Optional[str],
        *,
        destination: Optional[str],
        value: Any,
        attribute: Optional[str],
        link_id: Optional[str],
        query: Optional[str],
        recursive: bool,
        password: Optional[str] = None,
        created_after: Optional[int] = None,
        created_before: Optional[int] = None,
    ) -> dict[str, Any]: ...


def _load_schema() -> dict[str, Any]:
    """Load the bundled JSON schema without adding runtime validation."""
    return cast(
        dict[str, Any], json.loads(files("gofile_tool").joinpath("schema.json").read_text())
    )


def _verify_file(args: Namespace) -> dict[str, Any]:
    """Compute a file's SHA-256 digest and check any requested value."""
    digest = hashlib.sha256()
    with open(args.target, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if args.sha256 and actual.lower() != args.sha256.lower():
        raise GofileError("INTEGRITY_ERROR", "SHA-256 does not match")
    return {
        "path": args.target,
        "sha256": actual,
        "matched": True if args.sha256 else None,
    }


def _list_contents(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Return selected content details or expiring links."""
    selected = select_files(client.walk(args.target, password=password), **selection_options(args))
    if args.cmd == "links":
        return {
            "links": [
                {"id": item["id"], "name": item["name"], "url": item.get("link")}
                for item in selected
            ],
            "warning": "Links may expire; cookies and service access rules still apply",
        }
    return {
        "files": selected,
        "total": len(selected),
        "bytes": sum(item["size"] for item in selected),
    }


def _download_batch(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Download each validated batch target and collect per-target failures."""
    targets = read_targets(args.target)
    from gofile_tool.filesystem.paths import normalize_code

    targets = list(dict.fromkeys(normalize_code(target) for target in targets))
    results: list[dict[str, Any]] = []
    extra: dict[str, Any] = {}
    if getattr(args, "segments", 1) != 1:
        extra["segments"] = args.segments
    if getattr(args, "resume_segments", False):
        extra["resume_segments"] = True
    for target in targets:
        try:
            result = client.download(
                target,
                Path(args.out) / target,
                workers=args.workers,
                verify=not args.no_verify,
                password=password,
                dry_run=args.dry_run,
                refresh_links=args.refresh_links,
                **extra,
                **selection_options(args),
            )
            results.append(
                {"target": target, "files": result, "ok": all(item["ok"] for item in result)}
            )
        except GofileError as error:
            results.append({"target": target, "ok": False, "error": error.as_dict()})
    return {"jobs": results, "failed": sum(not job["ok"] for job in results)}


def _manage_content(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Validate management options and submit the selected operation."""
    if not args.yes and (
        args.cmd in ("empty-recycle", "delete-link")
        or (args.cmd == "set" and args.attribute == "expiry")
    ):
        raise GofileError("INVALID_INPUT", "Destructive management operation requires --yes")
    value = args.value
    if args.value_file:
        if value is not None:
            raise GofileError("INVALID_INPUT", "Use either --value or --value-file, not both")
        try:
            value = json.loads(Path(args.value_file).read_text(encoding="utf-8"))
        except ValueError:
            raise GofileError(
                "INVALID_INPUT", "--value-file does not contain valid JSON: " + args.value_file
            ) from None
    return client.manage(
        args.cmd,
        args.target,
        destination=args.destination,
        value=value,
        attribute=args.attribute,
        link_id=args.link_id,
        query=args.query,
        recursive=args.recursive,
        password=password if args.cmd in ("copy", "import", "search") else None,
        created_after=args.created_after,
        created_before=args.created_before,
    )


def _run_crypto(args: Namespace) -> dict[str, Any]:
    from gofile_tool.transfers.crypto import decrypt_file, encrypt_file, encrypt_filename

    if args.out == ".":
        raise GofileError("INVALID_INPUT", f"{args.cmd} requires explicit -o / --out FILE")
    secret = os.environ.get(args.key_env) if getattr(args, "key_env", None) else None
    recipient_pub = getattr(args, "recipient_pubkey", None)
    id_env = getattr(args, "identity_key_env", None)
    priv_key = os.environ.get(id_env) if id_env else None
    if args.cmd == "encrypt":
        if not secret and not recipient_pub:
            raise GofileError(
                "INVALID_INPUT",
                "encrypt requires --key-env ENV_VAR set to a non-empty passphrase (or --recipient-pubkey)",
            )
        kdf = getattr(args, "kdf", "pbkdf2")
        enc_names = bool(getattr(args, "encrypt_filenames", False))
        out_target: Union[str, Path] = args.out
        if enc_names:
            if not secret:
                raise GofileError("INVALID_INPUT", "--encrypt-filenames requires --key-env ENV_VAR")
            p_out = Path(args.out)
            out_target = p_out.parent / encrypt_filename(p_out.name, secret)
        if kdf == "pbkdf2" and not recipient_pub and secret and not enc_names:
            return encrypt_file(args.target, out_target, secret)
        return encrypt_file(
            args.target,
            out_target,
            secret,
            kdf=kdf,
            recipient_pubkey=recipient_pub,
        )
    if not secret and not priv_key:
        raise GofileError(
            "INVALID_INPUT",
            "decrypt requires --key-env ENV_VAR set to a non-empty passphrase (or --identity-key-env)",
        )
    if not priv_key and secret:
        return decrypt_file(args.target, args.out, secret)
    return decrypt_file(args.target, args.out, secret, private_key=priv_key)


def _run_sync(client: _ExtendedClient, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    from gofile_tool.transfers.sync import sync_bidirectional, sync_pull, sync_push

    hc_extra: dict[str, Any] = {}
    if getattr(args, "hash_cache", None):
        hc_extra["hash_cache"] = args.hash_cache
    if getattr(args, "bidirectional", False):
        if args.pull or getattr(args, "mirror", False):
            raise GofileError(
                "INVALID_INPUT", "--bidirectional cannot be combined with --pull or --mirror"
            )
        if not args.folder_id:
            raise GofileError(
                "INVALID_INPUT", "sync --bidirectional requires --folder-id FOLDER_ID"
            )
        return sync_bidirectional(
            client,
            args.target,
            args.folder_id,
            workers=args.workers,
            segments=getattr(args, "segments", 1),
            password=password,
            dry_run=args.dry_run,
            **hc_extra,
            **selection_options(args),
        )
    if args.pull:
        if getattr(args, "mirror", False):
            raise GofileError("INVALID_INPUT", "--mirror applies only to sync push, not --pull")
        return sync_pull(
            client,
            args.target,
            args.out,
            workers=args.workers,
            segments=getattr(args, "segments", 1),
            password=password,
            dry_run=args.dry_run,
        )
    if not args.folder_id:
        raise GofileError("INVALID_INPUT", "sync push requires --folder-id FOLDER_ID (or --pull)")
    mirror = bool(getattr(args, "mirror", False))
    if mirror and not args.dry_run and not args.yes:
        raise GofileError(
            "INVALID_INPUT", "sync --mirror deletes remote orphans and requires --yes"
        )
    return sync_push(
        client,
        args.target,
        args.folder_id,
        workers=min(args.workers, 256),
        dry_run=args.dry_run,
        mirror=mirror,
        **hc_extra,
        **selection_options(args),
    )


def _optional_passphrase(args: Namespace) -> Optional[str]:
    if not getattr(args, "key_env", None):
        return None
    val = os.environ.get(args.key_env)
    if not val:
        raise GofileError(
            "INVALID_INPUT", f"--key-env {args.key_env} is not set or empty in environment"
        )
    return str(val)


def execute_extended(
    client: _ExtendedClient, args: Namespace, password: Optional[str]
) -> dict[str, Any]:
    """Dispatch extended commands to focused handlers."""
    if args.cmd == "schema":
        return _load_schema()
    if args.cmd == "verify":
        return _verify_file(args)
    if args.cmd == "clean-locks":
        return clean_idle_locks(args.target)
    if args.cmd in ("encrypt", "decrypt"):
        return _run_crypto(args)
    from gofile_tool.cli.roadmap_handlers import dispatch_network

    roadmap = dispatch_network(client, args)
    if roadmap is not None:
        return roadmap
    if args.cmd == "quota":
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
    if args.cmd == "job-reconcile":
        from gofile_tool.jobs.reconcile import reconcile_upload_job

        if not args.job_dir:
            raise GofileError("INVALID_INPUT", "job-reconcile requires --job-dir DIRECTORY")
        return reconcile_upload_job(cast(Any, client), args.job_dir, apply=args.apply)
    if args.cmd == "sync":
        return _run_sync(client, args, password)
    if args.cmd == "pack-upload":
        from gofile_tool.transfers.pack import pack_upload

        pu_extra: dict[str, Any] = {}
        if getattr(args, "parity_shards", 0):
            pu_extra["parity_shards"] = int(args.parity_shards)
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
            **pu_extra,
        )
    if args.cmd == "pack-download":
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
    if args.cmd == "archive-upload":
        from gofile_tool.transfers.archive import archive_upload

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
            **au_extra,
            **selection_options(args),
        )
    if args.cmd == "archive-download":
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
    if args.cmd == "stream-upload":
        from gofile_tool.transfers.stream_io import stream_upload

        stream_name = getattr(args, "name", None) or (
            args.target if args.target and args.target != "-" else None
        )
        if not stream_name:
            raise GofileError("INVALID_INPUT", "stream-upload requires --name FILENAME")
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
    if args.cmd == "stream-download":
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
    if args.cmd == "dedup":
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
    if args.cmd == "clone":
        from gofile_tool.api.dedup import clone_content

        if not args.destination:
            raise GofileError("INVALID_INPUT", "clone requires --destination FOLDER_ID")
        return clone_content(client, args.target, args.destination, password=password)
    if args.cmd in (
        "keygen",
        "sign",
        "verify-sig",
        "pack-inspect",
        "archive-extract",
        "repo",
        "lifecycle",
        "watch",
        "git-lfs",
        "serve",
        "tui",
    ):
        from gofile_tool.cli import v030_handlers as h

        if args.cmd == "keygen":
            return h.run_keygen_command(args)
        if args.cmd == "sign":
            return h.run_sign_command(args)
        if args.cmd == "verify-sig":
            return h.run_verify_sig_command(args)
        if args.cmd == "pack-inspect":
            return h.run_pack_inspect_command(client, args, password)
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
    if args.cmd in ("tree", "links"):
        return _list_contents(client, args, password)
    if args.cmd == "batch":
        return _download_batch(client, args, password)
    return _manage_content(client, args, password)


def selection_options(args: Namespace) -> _Selection:
    return dict(
        include=args.include,
        exclude=args.exclude,
        min_size=args.min_size,
        max_size=args.max_size,
        max_files=args.max_files,
    )


def _read_lines(source: TextIO) -> list[str]:
    targets = []
    while True:
        line = source.readline(8193)
        if not line:
            break
        if line.endswith("\n"):
            line = line[:-1]
        if len(line) > 8192:
            raise GofileError("INVALID_INPUT", "Batch line exceeds 8192 characters")
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        targets.append(line)
        if len(targets) > MAX_BATCH_TARGETS:
            raise GofileError("INVALID_INPUT", f"Batch exceeds {MAX_BATCH_TARGETS} targets")
    if not targets:
        raise GofileError("INVALID_INPUT", "Batch contains no targets")
    return targets


def read_targets(filename: Union[str, os.PathLike[str]]) -> list[str]:
    """Read a bounded UTF-8 batch list from a file or `-` (stdin)."""
    if str(filename) == "-":
        return _read_lines(sys.stdin)
    with open(filename, encoding="utf-8") as source:
        return _read_lines(source)
