"""Per-command handlers for the extended CLI surface."""

import hashlib
import json
import os
from argparse import Namespace
from pathlib import Path
from typing import Any, Optional, Union

from gofile_tool.errors import GofileError
from gofile_tool.transfers.planning import select_files

from .schema import _ExtendedClient, read_targets, selection_options


def _verify_file(args: Namespace) -> dict[str, Any]:
    """Compute a file's SHA-256 digest and check any requested value."""
    digest = hashlib.sha256()
    with open(args.target, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if args.sha256 is not None and not args.sha256:
        raise GofileError("INVALID_INPUT", "--sha256 requires a non-empty value")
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
    if args.cmd == "register":
        return client.manage(
            "register",
            None,
            destination=None,
            value=args.email,
            attribute=None,
            link_id=None,
            query=None,
            recursive=False,
        )
    if not args.yes and (
        args.cmd in ("empty-recycle", "delete-link", "reset-token")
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
        delete_after_expiry=True if args.delete_after_expiry else None,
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
        if not args.dry_run and Path(args.target).exists():
            # The push side of a bidirectional run moves local bytes too; an
            # absent local directory means nothing to push (the pull side is
            # capped inside `sync_pull` against the exact remote bytes).
            from gofile_tool.policy import assert_path_bytes_planned

            assert_path_bytes_planned(
                args.target,
                getattr(args, "policy", None),
                recursive=True,
                selection=selection_options(args),
            )
        return sync_bidirectional(
            client,
            args.target,
            args.folder_id,
            workers=args.workers,
            segments=getattr(args, "segments", 1),
            password=password,
            dry_run=args.dry_run,
            policy=getattr(args, "policy", None),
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
            policy=getattr(args, "policy", None),
        )
    if not args.folder_id:
        raise GofileError("INVALID_INPUT", "sync push requires --folder-id FOLDER_ID (or --pull)")
    mirror = bool(getattr(args, "mirror", False))
    if mirror and not args.dry_run and not args.yes:
        raise GofileError(
            "INVALID_INPUT", "sync --mirror deletes remote orphans and requires --yes"
        )
    if not args.dry_run:
        from gofile_tool.policy import assert_path_bytes_planned

        assert_path_bytes_planned(
            args.target,
            getattr(args, "policy", None),
            recursive=True,
            selection=selection_options(args),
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
