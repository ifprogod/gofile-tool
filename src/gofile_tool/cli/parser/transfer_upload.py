"""Argument definitions for upload jobs, sync, and object options."""

import argparse

from gofile_tool.cli.units import byte_rate, byte_size, duration


def _add_upload_options(transfer: argparse._ActionsContainer) -> None:
    """Upload job, sync direction, pack chunk, archive, and link refresh options."""
    transfer.add_argument(
        "--upload-workers",
        type=int,
        default=1,
        help="parallel workers for recursive upload, 1..256 (default 1)",
    )
    transfer.add_argument(
        "--verify",
        dest="no_verify",
        action="store_false",
        default=argparse.SUPPRESS,
        help="enable hashes; override a profile",
    )
    transfer.add_argument("--no-verify", action="store_true", help="explicit size-only validation")
    transfer.add_argument(
        "--replace",
        action="store_true",
        help="single file: swap an existing same-name file in --folder-id (upload under a "
        "temp name, verify, delete the old records, rename) — never deletes before the "
        "new bytes verify",
    )
    transfer.add_argument(
        "--limit-rate", "--rate", type=byte_rate, default=0, help="aggregate bytes/sec; 0 unlimited"
    )
    transfer.add_argument("--job-dir", help="private upload job directory outside source")
    transfer.add_argument(
        "--root",
        default=".",
        help=("history/webui: directory scanned for job journals (default the working directory)"),
    )
    transfer.add_argument("--size", type=int, help="history: exact file size in bytes")
    transfer.add_argument("--md5", help="history: MD5 digest to look up")
    transfer.add_argument(
        "--limit", type=int, default=50, help="history: stop after this many matches (default 50)"
    )
    transfer.add_argument(
        "--export",
        metavar="FILE",
        help=(
            "history: also write the matches as JSON Lines to FILE; the file is create-only "
            "(an existing path is a COLLISION) and a symlink is refused"
        ),
    )
    transfer.add_argument(
        "--resume", action="store_true", help="resume job after verifying completed files"
    )
    transfer.add_argument(
        "--reconcile",
        action="store_true",
        help="reconcile inflight upload records against remote metadata before --resume",
    )
    transfer.add_argument(
        "--journal-backend",
        choices=("json", "sqlite"),
        default="json",
        help="durable upload journal backend: json (default) or sqlite (O(1) WAL)",
    )
    transfer.add_argument(
        "--apply",
        action="store_true",
        help="job-reconcile/clean-locks/cleanup: apply changes (saves timestamped backup)",
    )
    transfer.add_argument(
        "--older-than",
        metavar="DURATION",
        type=duration,
        default=86400,
        help="cleanup: only remove temp directories idle this long (default 24h)",
    )
    transfer.add_argument(
        "--resume-older-than",
        metavar="DURATION",
        type=duration,
        default=2592000,
        help="cleanup: only remove pack-upload resume journals idle this long (default 30d)",
    )
    transfer.add_argument(
        "--summary",
        action="store_true",
        help="job-status: report counts only, without decoding every file row",
    )
    transfer.add_argument(
        "--pull",
        action="store_true",
        help="sync: pull remote folder into local --out (default sync direction is push)",
    )
    transfer.add_argument(
        "--mirror",
        action="store_true",
        help="sync: prune remote orphan files/folders not present locally (requires --yes unless --dry-run)",
    )
    transfer.add_argument(
        "--bidirectional",
        action="store_true",
        help="sync: two-way merge with --folder-id; changed local files replace remote copies",
    )
    transfer.add_argument(
        "--chunk-size",
        type=byte_size,
        default=64 * 1024 * 1024,
        help="pack-upload: chunk size >=1MiB (default 64MiB; parity packs raise it above 128 shards)",
    )
    transfer.add_argument(
        "--compression",
        choices=("auto", "off"),
        default="auto",
        help="pack-upload: wire compression for parts (auto: deflate/zstd when beneficial, off: raw)",
    )
    transfer.add_argument(
        "--no-resume",
        action="store_true",
        help="pack-upload: ignore the local resume journal and re-upload every part",
    )
    transfer.add_argument(
        "--name",
        help="stream-upload / archive-upload: remote filename override",
    )
    transfer.add_argument(
        "--file",
        dest="file_name",
        help="stream-download: select specific filename inside a multi-file folder",
    )
    transfer.add_argument(
        "--overwrite",
        action="store_true",
        help="archive-download: overwrite existing extracted files",
    )
    transfer.add_argument(
        "--key-env",
        help="encrypt/decrypt/archive/repo: environment variable containing passphrase",
    )
    transfer.add_argument(
        "--refresh-links",
        action="store_true",
        help="refresh denied download links once with identity checks",
    )
    transfer.add_argument(
        "--sign-plan",
        action="store_true",
        help="dry-run: sign the plan and include plan_token for a later --plan-token run",
    )
    transfer.add_argument(
        "--plan-token",
        metavar="TOKEN",
        help="verify the signed plan token against the current tree before any network call",
    )
    transfer.add_argument(
        "--stream-json",
        action="store_true",
        help="emit JSON Lines progress events (command_start/item_done/command_done, plus upload_start/file_done/upload_done) before the final envelope",
    )
    transfer.add_argument(
        "--verify-sample",
        type=float,
        default=0.0,
        metavar="PCT",
        help="after upload, re-download PCT percent of files (0..100) and compare SHA-256 hashes",
    )
    transfer.add_argument(
        "--verify-sample-seed",
        type=int,
        default=None,
        metavar="N",
        help="deterministic sampling seed for --verify-sample (default 0)",
    )
    transfer.add_argument(
        "--idempotency-key",
        nargs="?",
        const="auto",
        default=None,
        metavar="KEY",
        help="replay a completed upload result instead of sending twice; omit KEY for a "
        "plan+destination key bucketed over 10 minutes",
    )
