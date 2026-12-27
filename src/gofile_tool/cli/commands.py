"""Dispatch commands without terminal or UI concerns."""

import math
import sys
from argparse import Namespace
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional, Protocol, Union, cast

from gofile_tool import __version__
from gofile_tool.cli.extended_commands import (
    COMMANDS,
    _ExtendedClient,
    execute_extended,
    selection_options,
)
from gofile_tool.cli.stream_events import command_events, emit_event, emit_item_events
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.store import ANCHORED
from gofile_tool.process_hardening import hardening_report as _hardening_report
from gofile_tool.transfers import intent as intent_store
from gofile_tool.transfers.plan_token import compute_plan_hash
from gofile_tool.transfers.upload_plan import UploadPlan, plan_upload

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
        self,
        source: str,
        folder_id: Optional[str] = None,
        public: bool = False,
        *,
        expected: Optional[Mapping[str, int]] = None,
        replace: bool = False,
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
    if getattr(args, "adaptive_schedule", False):
        extra["adaptive_schedule"] = True
    if getattr(args, "region_probe", False):
        extra["region_probe"] = True
    if getattr(args, "use_cache", False):
        extra["use_cache"] = True
    if getattr(args, "cache_size", None) is not None:
        extra["cache_size"] = args.cache_size
    extra["policy_file"] = getattr(args, "policy", None)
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


def _verify_upload_sample(
    client: _DispatchClient,
    args: Namespace,
    data: dict[str, Any],
    percent: float,
    seed: Optional[int],
    envelope: dict[str, Any],
) -> None:
    """Attach the `verify_sample` report to `data`; raise INTEGRITY_ERROR on mismatch."""
    if percent <= 0:
        return
    from gofile_tool.transfers.verify_sample import verify_sampled_upload

    entries = [item for item in data.get("files", []) if item.get("ok") and item.get("file_id")]
    if not entries and data.get("file_id"):
        entries = [
            {
                "file": str(args.target),
                "file_id": data.get("file_id"),
                "sha256": data.get("sha256"),
            }
        ]
    report = verify_sampled_upload(
        client,
        entries,
        percent=percent,
        seed=int(seed or 0),
        source_root=str(args.target),
    )
    data["verify_sample"] = report
    if report["mismatch"]:
        envelope["data"] = data
        raise GofileError(
            "INTEGRITY_ERROR",
            f"{len(report['mismatch'])} of {report['sampled']} sampled file(s) failed "
            "hash re-verification after upload",
        )


def _idempotency_key(args: Namespace, plan_hash: str) -> str:
    """Resolve the upload idempotency key; callers reach this only with the flag set."""
    key = intent_store.resolve_key(
        getattr(args, "idempotency_key", None), plan_hash, str(args.folder_id or "")
    )
    return cast(str, key)


def _replay_or_none(
    key: str,
    envelope: dict[str, Any],
    expect: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Return the stored `done` result for `key`, or `None` when a fresh run is needed.

    When `expect` maps request fingerprints (plan hash, destination, kind) to
    their current values, a stored result for a *different* request is rejected
    instead of replayed — otherwise a reused key would report success for
    content that was never uploaded.
    """
    prior = intent_store.load(key)
    if prior is None:
        return None
    if prior.get("state") == "inflight":
        # The previous attempt's outcome is unknown (crash between send and
        # mark_done); say so instead of silently re-sending.
        envelope["warnings"].append(
            f"Idempotency key {key[:16]}... has an unfinished prior attempt; "
            "the file may already exist on the server"
        )
        return None
    if prior.get("state") != "done" or "result" not in prior:
        return None
    if expect:
        for field, current in expect.items():
            stored = prior.get(field)
            if stored is None and field == "public":
                # Intents written before visibility was recorded cannot prove
                # the stored result matches `--public`; replaying would report
                # success for a flag that never ran.
                raise GofileError(
                    "INVALID_INPUT",
                    f"Idempotency key {key[:16]}... was already used before visibility "
                    "was recorded; choose a new --idempotency-key",
                )
            if stored is not None and stored != current:
                raise GofileError(
                    "INVALID_INPUT",
                    f"Idempotency key {key[:16]}... was already used for a different "
                    f"upload ({field} mismatch); choose a new --idempotency-key",
                )
    envelope["warnings"].append(
        f"Replayed the stored result for idempotency key {key[:16]}...; the upload was not re-sent"
    )
    result = prior["result"]
    return result if isinstance(result, dict) else {"result": result}


def _emit_replay_events(args: Namespace, result: dict[str, Any]) -> None:
    """Re-emit completion progress for a replayed idempotency result.

    A replay returns the stored outcome without re-sending anything, so without
    this the consumer sees ``upload_start`` but never the matching per-file
    completion events a fresh run would have produced. Whether they reach
    stdout stays with ``emit_event`` (``--stream-json``); other presentation
    modes record nothing and keep envelopes byte-identical.
    """
    files = result.get("files")
    if isinstance(files, list):
        skipped = 0
        recorded = 0
        for record in files:
            if not isinstance(record, dict):
                continue
            recorded += 1
            if record.get("skipped"):
                skipped += 1
            emit_event(
                args,
                {
                    "event": "file_done",
                    "file": record.get("file"),
                    "ok": bool(record.get("ok", True)),
                    "skipped": bool(record.get("skipped", False)),
                    "file_id": record.get("file_id"),
                    "size": record.get("size"),
                    "sha256": record.get("sha256"),
                },
            )
        emit_event(
            args,
            {
                "event": "upload_done",
                "uploaded": recorded - skipped,
                "skipped": skipped,
                "failed": int(result.get("failed", 0) or 0),
            },
        )
        return
    emit_event(
        args,
        {
            "event": "file_done",
            "file": str(getattr(args, "target", "")),
            "ok": bool(result.get("ok", True)),
            "skipped": True,
            "file_id": result.get("file_id"),
            "size": result.get("size"),
            "sha256": result.get("sha256"),
        },
    )


def _execute_upload(
    client: _DispatchClient, args: Namespace, password: Optional[str], envelope: dict[str, Any]
) -> object:
    data: dict[str, Any]
    sign_plan = bool(getattr(args, "sign_plan", False))
    plan_token = getattr(args, "plan_token", None)
    sample_percent = float(getattr(args, "verify_sample", 0.0) or 0.0)
    sample_seed = getattr(args, "verify_sample_seed", None)
    # NaN slips through both range comparisons, so reject non-finite values first.
    if not math.isfinite(sample_percent) or sample_percent < 0 or sample_percent > 100:
        raise GofileError("INVALID_INPUT", "--verify-sample must be between 0 and 100")
    if sample_seed is not None and sample_percent <= 0:
        raise GofileError("INVALID_INPUT", "--verify-sample-seed requires --verify-sample")
    if sample_percent > 0 and args.dry_run:
        raise GofileError("INVALID_INPUT", "--verify-sample requires a real run")
    idem_key_arg = getattr(args, "idempotency_key", None)
    if idem_key_arg is not None and args.dry_run:
        raise GofileError("INVALID_INPUT", "--idempotency-key requires a real run")
    if sign_plan and not args.dry_run:
        raise GofileError("INVALID_INPUT", "--sign-plan requires --dry-run")
    # A supplied-but-empty token (``--plan-token "$TOKEN"`` with an empty
    # variable) must reach verification instead of silently disabling the guard.
    if plan_token is not None and args.dry_run:
        raise GofileError("INVALID_INPUT", "--plan-token cannot be combined with --dry-run")
    verified_plan_hash: Optional[str] = None
    if plan_token is not None:
        from gofile_tool.transfers.plan_token import verify_plan_token

        fresh_plan = plan_upload(args.target, recursive=args.recursive, **selection_options(args))
        verify_plan_token(str(plan_token), fresh_plan)
        verified_plan_hash = compute_plan_hash(fresh_plan)

    def _reject_source_drift() -> Optional[UploadPlan]:
        """Re-plan just before sending so execution matches the verified token.

        Without this, another process could change the source between token
        verification and the actual upload: the token would be accepted for
        different content than what is sent. The fresh plan is returned so the
        caller can bind its per-file identities to the descriptors the upload
        actually opens (closing the remaining check-then-open gap).
        """
        if verified_plan_hash is None:
            return None
        current = plan_upload(args.target, recursive=args.recursive, **selection_options(args))
        if compute_plan_hash(current) != verified_plan_hash:
            raise GofileError(
                "INVALID_INPUT",
                "Source changed after --plan-token verification; "
                "re-run --dry-run --sign-plan and retry",
            )
        return current

    if args.dry_run:
        plan: dict[str, Any] = dict(
            plan_upload(args.target, recursive=args.recursive, **selection_options(args))
        )
        plan["plan_hash"] = compute_plan_hash(plan)
        if sign_plan:
            from gofile_tool.transfers.plan_token import sign_plan_token

            plan["plan_token"] = sign_plan_token(str(plan["plan_hash"]))
        return plan
    from gofile_tool.policy import assert_bytes_planned, planned_bytes_cap

    policy_file = getattr(args, "policy", None)
    if planned_bytes_cap(policy_file) is not None:
        # Safety walk only runs when the active policy actually caps bytes.
        capped_plan = plan_upload(args.target, recursive=args.recursive, **selection_options(args))
        assert_bytes_planned(capped_plan["total_bytes"], policy_file)
    if args.recursive:
        if args.public:
            raise GofileError("INVALID_INPUT", "Recursive upload does not publish parent folders")
        if getattr(args, "replace", False):
            raise GofileError(
                "INVALID_INPUT",
                "--replace applies to single-file uploads; recursive trees keep append semantics",
            )
        tree_extra: dict[str, Any] = {}
        if getattr(args, "upload_workers", 1) != 1:
            tree_extra["workers"] = args.upload_workers
        if getattr(args, "reconcile", False):
            tree_extra["reconcile"] = True
        if getattr(args, "journal_backend", "json") != "json":
            tree_extra["journal_backend"] = args.journal_backend
        tree_plan_hash = None
        tree_key: Optional[str] = None
        if idem_key_arg is not None:
            tree_plan_hash = compute_plan_hash(
                plan_upload(args.target, recursive=True, **selection_options(args))
            )
            tree_key = _idempotency_key(args, tree_plan_hash)
            replayed = _replay_or_none(
                tree_key,
                envelope,
                expect={
                    "plan_hash": tree_plan_hash,
                    "dest": str(args.folder_id or ""),
                    "kind": "tree",
                },
            )
            if replayed is not None:
                _emit_replay_events(args, replayed)
                return replayed
            intent_store.mark_inflight(
                tree_key,
                kind="tree",
                plan_hash=tree_plan_hash,
                dest=str(args.folder_id or ""),
                job_dir=str(args.job_dir or ""),
            )
        _reject_source_drift()
        tree_upload_extra: dict[str, Any] = {}
        if verified_plan_hash is not None:
            # Bind the token-verified plan to the identities `prepare_job`
            # stats: a source change between the recheck and the tree's own
            # plan must fail instead of uploading unverified content.
            tree_upload_extra["expected_plan_hash"] = verified_plan_hash
        data = client.upload_tree(
            args.target,
            args.folder_id,
            args.job_dir,
            resume=args.resume,
            on_event=lambda event: emit_event(args, event),
            **tree_extra,
            **tree_upload_extra,
            **selection_options(args),
        )
        if data["failed"]:
            # Leave the intent `inflight`: marking a partial run `done` would make
            # a retry replay it as a success and block resuming with the same key.
            envelope["data"] = data
            raise GofileError(
                "PARTIAL_FAILURE", "Upload job stopped; inspect journal before resuming"
            )
        if tree_plan_hash is not None:
            intent_store.mark_done(
                tree_key,  # type: ignore[arg-type]
                data,
                kind="tree",
                plan_hash=tree_plan_hash,
                dest=str(args.folder_id or ""),
                job_dir=str(args.job_dir or ""),
            )
        _verify_upload_sample(client, args, data, sample_percent, sample_seed, envelope)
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
    total_bytes: Optional[int] = None
    try:
        if Path(args.target).is_file():
            total_bytes = Path(args.target).stat().st_size
    except OSError:
        total_bytes = None
    emit_event(args, {"event": "upload_start", "total_files": 1, "total_bytes": total_bytes})
    single_key: Optional[str] = None
    if idem_key_arg is not None:
        single_plan_hash = compute_plan_hash(
            plan_upload(args.target, recursive=False, **selection_options(args))
        )
        single_key = _idempotency_key(args, single_plan_hash)
        # Visibility is part of the request: replaying a stored result while
        # toggling `--public` would report success for a flag that never ran.
        single_public = bool(getattr(args, "public", False))
        replayed = _replay_or_none(
            single_key,
            envelope,
            expect={
                "plan_hash": single_plan_hash,
                "dest": str(args.folder_id or ""),
                "kind": "single",
                "public": single_public,
            },
        )
        if replayed is not None:
            _emit_replay_events(args, replayed)
            return replayed
        intent_store.mark_inflight(
            single_key,
            kind="single",
            plan_hash=single_plan_hash,
            dest=str(args.folder_id or ""),
            public=single_public,
        )
    drift_plan = _reject_source_drift()
    planned_first: Optional[Any] = None
    if drift_plan is not None:
        planned_first = next((f for f in drift_plan.get("files") or [] if f.get("ok")), None)
    upload_expected: Optional[dict[str, int]] = None
    if planned_first is not None:
        # Bind the verified identities to the descriptor `upload` opens so a
        # swap between this check and `open_source` fails instead of sending
        # content the token never covered.
        upload_expected = cast(
            dict[str, int],
            dict(planned_first["source_identity"], size=int(planned_first["size"])),
        )
    data = client.upload(
        args.target,
        folder_id=args.folder_id,
        public=args.public,
        expected=upload_expected,
        replace=bool(getattr(args, "replace", False)),
    )
    emit_event(
        args,
        {
            "event": "file_done",
            "file": str(args.target),
            "ok": bool(data.get("ok", True)),
            "skipped": False,
            "file_id": data.get("file_id"),
            "size": data.get("size"),
            "sha256": data.get("sha256"),
        },
    )
    if not data.get("ok", True):
        envelope["data"] = data
        raise GofileError("PARTIAL_FAILURE", "Upload completed, but publishing failed")
    _verify_upload_sample(client, args, data, sample_percent, sample_seed, envelope)
    # Persist success only after sampled verification passes; a mismatch must not
    # leave a `done` intent that a retry would replay without re-checking.
    if single_key is not None and data.get("ok", True) and data.get("file_id"):
        intent_store.mark_done(
            single_key,
            data,
            kind="single",
            plan_hash=single_plan_hash,
            dest=str(args.folder_id or ""),
            public=single_public,
        )
    return data


def _record_website_script_sha(sha: Optional[str], warnings: list[str]) -> None:
    """Warn once when Gofile's website script changed since the last doctor run.

    The baseline lives under `$XDG_STATE_HOME/gofile-tool`; a failed read or
    write is best-effort and never fails the doctor report itself.
    """
    if not sha:
        return
    from gofile_tool.telemetry import state_dir

    path = state_dir() / "website-script.sha256"
    try:
        previous = path.read_text(encoding="utf-8").strip() if path.is_file() else None
    except OSError:
        previous = None
    if previous and previous != sha:
        warnings.append(
            "Gofile's website script changed since the last doctor run "
            f"({previous[:12]} -> {sha[:12]}); website tokens may fail until gofile-tool "
            "adapts. Update the tool and re-run `gft doctor`; see the troubleshooting "
            "guide for the recovery playbook."
        )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sha + "\n", encoding="utf-8")
    except OSError:
        pass  # best-effort state; a failed write must not fail doctor


def _execute_doctor(client: _DispatchClient, args: Namespace, envelope: dict[str, Any]) -> object:
    data: dict[str, Any]
    data = {
        "version": __version__,
        "python": sys.version.split()[0],
        "proxy_mode": "explicit-only" if client.proxy else "requests-environment/default",
        "auth_mode": args.auth_mode,
        "automatic_tor": False,
        "filesystem_guard": "posix-dirfd-nofollow" if ANCHORED else "portable-private-directory",
        "hardening": _hardening_report(),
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
                script_sha = getattr(client.provider, "script_sha256", None)
                data["website_script_sha256"] = script_sha
                _record_website_script_sha(script_sha, envelope.setdefault("warnings", []))
    return data


def _record_tier_warnings(result: Any, envelope: dict[str, Any]) -> None:
    """Surface free-tier limits after `gft account` so surprises show up up front."""
    if not isinstance(result, dict):
        return
    account = result.get("data")
    tier = account.get("tier") if isinstance(account, dict) else None
    if not isinstance(tier, str) or tier == "premium":
        return
    limits = (
        "free-tier limits apply: ephemeral storage (about 10 days without downloads), "
        "100 GB / 30 days traffic counted per IP address, 10,000 contents; "
        "API listings, search, copy, move, import, and direct links require Premium"
    )
    prefix = "guest tier: " if tier == "guest" else f"{tier} tier: "
    envelope.setdefault("warnings", []).append(prefix + limits)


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
        with command_events(args, command):
            data = execute_extended(client, args, password)
            # Items land before `command_done` so a consumer sees progress inside the run.
            emit_item_events(args, command, data)
        if command == "account":
            _record_tier_warnings(data, envelope)
        if command == "batch" and data["failed"]:
            envelope["data"] = data
            raise GofileError("PARTIAL_FAILURE", "Some batch jobs failed")
        if command == "pack-heal":
            heal = data.get("heal") or {}
            failed = int(heal.get("failed") or 0)
            if failed:
                envelope["data"] = data
                raise GofileError(
                    "PARTIAL_FAILURE",
                    f"{failed} of {heal.get('missing_before', failed)} pack shards failed to heal",
                )
            missing_after = int((heal.get("verify") or {}).get("missing_after") or 0)
            if missing_after:
                envelope["data"] = data
                raise GofileError(
                    "INTEGRITY_ERROR",
                    f"{missing_after} pack shards still missing after heal",
                )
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
