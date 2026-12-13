"""Dispatch commands without terminal or UI concerns."""

import sys
from argparse import Namespace
from pathlib import Path
from typing import Any, Optional, Protocol, Union

from gofile_tool import __version__
from gofile_tool.cli.extended_commands import (
    COMMANDS,
    _ExtendedClient,
    execute_extended,
    selection_options,
)
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import ANCHORED
from gofile_tool.transfers.upload_plan import plan_upload

# Expose stable diagnostic states; never use these values as website credentials.
PROVIDER_READY = "ok"
PROVIDER_UNAVAILABLE = "unavailable"


class _DispatchClient(_ExtendedClient, Protocol):
    """Define the client surface used by the dynamic argparse dispatcher."""

    token: Optional[str]
    proxy: Optional[str]
    timeout: float
    provider: Any
    deadline: float

    def session(self) -> Any:
        """Return the session used for API and transfer requests."""
        ...

    def remaining(self, end: float) -> float:
        """Return the seconds left before the deadline `end`."""
        ...

    def new_account(self) -> bool:
        """Create a guest account and store its token."""
        ...

    def info(
        self,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        *,
        sort_field: Optional[str] = None,
        sort_direction: Optional[int] = None,
        content_filter: Optional[str] = None,
        max_depth: Optional[int] = None,
    ) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...

    def upload(
        self, source: str, folder_id: Optional[str] = None, public: bool = False
    ) -> dict[str, Any]:
        """Upload one local file and return its remote record."""
        ...

    def upload_tree(
        self,
        source: str,
        destination: Optional[str],
        job_dir: Optional[str],
        *,
        resume: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Upload a directory tree through a durable journal."""
        ...

    def download(self, code: str, outdir: Union[str, Path], **kwargs: Any) -> list[dict[str, Any]]:
        """Download a file or folder into `outdir` and return one record per file."""
        ...

    def set_public(
        self,
        content_id: Optional[str] = None,
        code: Optional[str] = None,
        parent_id: Optional[str] = None,
        *,
        public: bool = True,
    ) -> bool:
        """Publish owned content (`public=True`) or make it private again (`public=False`)."""
        ...

    def delete(self, *ids: str) -> dict[str, Any]:
        """Delete the given content ids (owner token required)."""
        ...


def _execute_download(
    client: _DispatchClient, args: Namespace, password: Optional[str], envelope: dict[str, Any]
) -> object:
    data: dict[str, Any]
    extra: dict[str, Any] = {}
    if getattr(args, "segments", 1) != 1:
        extra["segments"] = args.segments
    if getattr(args, "resume_segments", False):
        extra["resume_segments"] = True
    files = client.download(
        args.target,
        args.out,
        workers=args.workers,
        verify=not args.no_verify,
        password=password,
        dry_run=args.dry_run,
        refresh_links=args.refresh_links,
        **extra,
        **selection_options(args),
    )
    data = {"files": files, "total": len(files), "failed": sum(not f["ok"] for f in files)}
    if data["failed"]:
        envelope["data"] = data
        raise GofileError("PARTIAL_FAILURE", f"{data['failed']} of {data['total']} files failed")
    return data


def _execute_upload(
    client: _DispatchClient, args: Namespace, password: Optional[str], envelope: dict[str, Any]
) -> object:
    data: dict[str, Any]
    if args.dry_run:
        return plan_upload(args.target, recursive=args.recursive, **selection_options(args))
    if args.recursive:
        if args.public:
            raise GofileError("INVALID_INPUT", "Recursive upload does not publish parent folders")
        tree_extra: dict[str, Any] = {}
        if getattr(args, "upload_workers", 1) != 1:
            tree_extra["workers"] = args.upload_workers
        if getattr(args, "reconcile", False):
            tree_extra["reconcile"] = True
        if getattr(args, "journal_backend", "json") != "json":
            tree_extra["journal_backend"] = args.journal_backend
        data = client.upload_tree(
            args.target,
            args.folder_id,
            args.job_dir,
            resume=args.resume,
            **tree_extra,
            **selection_options(args),
        )
        if data["failed"]:
            envelope["data"] = data
            raise GofileError(
                "PARTIAL_FAILURE", "Upload job stopped; inspect journal before resuming"
            )
        return data
    if (
        args.resume
        or args.job_dir
        or args.include
        or args.exclude
        or args.min_size
        or args.max_size is not None
        or args.max_files != 10_000_000
    ):
        raise GofileError(
            "INVALID_INPUT", "Upload selection/job options require --recursive or --dry-run"
        )
    if not client.token and not args.export_token:
        raise GofileError(
            "INVALID_INPUT",
            "Guest upload requires --export-token FILE to preserve management credentials",
        )
    data = client.upload(args.target, folder_id=args.folder_id, public=args.public)
    if not data.get("ok", True):
        envelope["data"] = data
        raise GofileError("PARTIAL_FAILURE", "Upload completed, but publishing failed")
    return data


def _execute_doctor(client: _DispatchClient, args: Namespace, envelope: dict[str, Any]) -> object:
    data: dict[str, Any]
    data = {
        "version": __version__,
        "python": sys.version.split()[0],
        "proxy_mode": "explicit-only" if client.proxy else "requests-environment/default",
        "auth_mode": args.auth_mode,
        "automatic_tor": False,
        "filesystem_guard": "posix-dirfd-nofollow" if ANCHORED else "portable-private-directory",
        "browser_sandbox": not args.browser_no_sandbox,
    }
    if args.network_only:
        from gofile_tool.api.network_probe import _ENDPOINTS, probe_endpoints

        data["network_checks"] = probe_endpoints(client)
        if args.network_strict and (
            len(data["network_checks"]) != len(_ENDPOINTS)
            or any(not check["reachable"] for check in data["network_checks"])
        ):
            envelope["data"] = data
            raise GofileError(
                "NETWORK_ERROR",
                "One or more network endpoints could not be reached",
                retryable=True,
            )
        return data
    if args.target:
        data["content"] = client.info(args.target)
    else:
        if not client.token:
            client.new_account()
        data["account_available"] = True
        if args.auth_mode in ("browser", "quickjs", "auto"):
            try:
                client.provider.get(client.token, timeout=client.timeout)
            except GofileError as error:
                data["website_token_provider"] = PROVIDER_UNAVAILABLE
                data["website_token_error"] = error.as_dict()
            else:
                data["website_token_provider"] = PROVIDER_READY
                data["website_script_sha256"] = getattr(client.provider, "script_sha256", None)
    return data


def execute(
    client: _DispatchClient,
    args: Namespace,
    password: Optional[str],
    envelope: dict[str, Any],
) -> object:
    """Dispatch the parsed command on `client` and return its result data."""
    data: dict[str, Any]
    command = args.cmd
    if command == "guest":
        client.new_account()
        return {"kind": "guest", "credential_file": args.export_token}
    if command == "login":
        client.manage(
            "account",
            None,
            destination=None,
            value=None,
            attribute=None,
            link_id=None,
            query=None,
            recursive=False,
        )
        return {"authenticated": True, "credential_file": args.export_token}
    if command == "job-status":
        from gofile_tool.jobs.journal import job_status

        return job_status(args.job_dir, summary=bool(getattr(args, "summary", False)))
    if command in COMMANDS:
        data = execute_extended(client, args, password)
        if command == "batch" and data["failed"]:
            envelope["data"] = data
            raise GofileError("PARTIAL_FAILURE", "Some batch jobs failed")
        return data
    if command == "info":
        return client.info(
            args.target,
            page=args.page if args.page is not None else 1,
            page_size=args.page_size if args.page_size is not None else 100,
            password=password,
            sort_field=args.sort_field,
            sort_direction=args.sort_direction,
            content_filter=args.content_filter,
            max_depth=args.max_depth,
        )
    if command == "download":
        return _execute_download(client, args, password, envelope)
    if command == "upload":
        return _execute_upload(client, args, password, envelope)
    if command == "public":
        make_private = bool(getattr(args, "private", False))
        return {"public": client.set_public(code=args.target, public=not make_private)}
    if command == "delete":
        if not args.yes:
            raise GofileError("INVALID_INPUT", "Delete requires --yes; only delete content you own")
        return client.delete(*args.target.split(","))
    if command == "doctor":
        return _execute_doctor(client, args, envelope)
    raise GofileError("INVALID_INPUT", "Unsupported command")
