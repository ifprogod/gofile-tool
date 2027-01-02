"""Argument definitions for the transfer commands."""

import argparse

from gofile_tool.cli.units import byte_size
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS

from .spec import Parser
from .transfer_crypto import _add_crypto_options
from .transfer_service import _add_service_options
from .transfer_upload import _add_upload_options


def _add_transport_options(transfer: argparse._ActionsContainer) -> None:
    """Destination, parallelism, segment resume, pacing, and hash cache options."""
    transfer.add_argument("-o", "--out", default=".", help="output directory or file")
    transfer.add_argument(
        "-w", "--workers", type=int, default=4, help="parallel files, 1..1024 (default 4)"
    )
    transfer.add_argument(
        "--segments",
        type=int,
        default=1,
        help="parallel HTTP Range segments per file, 1..128 (default 1)",
    )
    transfer.add_argument(
        "--resume-segments",
        action="store_true",
        help="download: persist .part.gftseg bitmap to resume interrupted multi-segment downloads",
    )
    transfer.add_argument(
        "--adaptive-schedule",
        dest="adaptive_schedule",
        action="store_true",
        help="download: shrink segment concurrency when throughput collapses; a failed or "
        "overdue segment is requeued once at the back of the line",
    )
    transfer.add_argument(
        "--region-probe",
        dest="region_probe",
        action="store_true",
        help="download: probe the file's candidate store hosts over HTTPS at transfer start "
        "and download from the lowest-latency one (host rewrite only; no mid-transfer failover)",
    )
    transfer.add_argument(
        "--adaptive-rate",
        action="store_true",
        help="enable AIMD congestion-aware worker/request pacing",
    )
    transfer.add_argument(
        "--max-rps",
        type=float,
        default=0,
        help="cooperative ceiling: never exceed N API requests/sec (0 = unlimited)",
    )
    transfer.add_argument(
        "--hash-cache",
        help="sync/watch/lifecycle: SQLite local (dev, inode, size, mtime_ns) hash cache file",
    )
    transfer.add_argument(
        "--use-cache",
        action="store_true",
        help="download: reuse verified blobs from the local content-addressed cache; verified downloads fill it",
    )
    transfer.add_argument(
        "--cache-size",
        type=byte_size,
        help="download: blob cache quota with LRU eviction (default 5G, env GFT_CACHE_MAX_BYTES)",
    )


def _add_pack_and_archive_options(transfer: argparse._ActionsContainer) -> None:
    """Pack parity, direct unpack, and archive compression options."""
    transfer.add_argument(
        "--parity-shards",
        type=int,
        default=0,
        help="pack-upload: Reed-Solomon GF(2^8) parity shards, 0..64 (default 0; <=128 data shards)",
    )
    transfer.add_argument(
        "--direct-unpack",
        action="store_true",
        help="pack-download: zero-staging parallel pwrite reconstruction",
    )
    transfer.add_argument(
        "--source",
        choices=("auto", "local", "parity"),
        default="auto",
        help="pack-heal: repair source (auto: --source-file when given, else parity; default auto)",
    )
    transfer.add_argument(
        "--source-file",
        help="pack-heal: intact local original to re-slice missing parts from",
    )
    transfer.add_argument(
        "--archive-compression",
        choices=("gzip", "zstd", "none"),
        default="gzip",
        help="archive-upload: compression codec (gzip, zstd, or none; none without encryption adds the .gftidx.json index for archive-extract)",
    )
    transfer.add_argument(
        "--member",
        help="archive-extract: relative member path inside an indexed .tar (+ .gftidx.json)",
    )


def _add_selection_options(transfer: argparse._ActionsContainer) -> None:
    """Destination folder, region, visibility, confirmation, and file selection options."""
    transfer.add_argument("--folder-id", help="owned destination folder for upload or sync")
    transfer.add_argument(
        "--upload-region",
        choices=UPLOAD_REGIONS,
        default="auto",
        help="upload region (`fastest` probes lowest-latency endpoint; default: auto)",
    )
    transfer.add_argument("--public", action="store_true", help="publish uploaded file and parent")
    transfer.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="confirm deletion or expiry changes without a prompt",
    )
    transfer.add_argument("--include", help="relative-path glob to include")
    transfer.add_argument("--exclude", help="relative-path glob to exclude")
    transfer.add_argument("--min-size", type=byte_size, default=0, help="minimum bytes")
    transfer.add_argument("--max-size", type=byte_size, help="maximum bytes")
    transfer.add_argument(
        "--max-files",
        type=int,
        default=10_000_000,
        help="selection limit per link (default 10000000)",
    )
    transfer.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help=(
            "plan transfers (upload planning reads local metadata only) "
            "or print the rclone argv for serve --mount"
        ),
    )


def _add_transfer_arguments(parser: Parser) -> None:
    """Declare transfer options in grouped help sections instead of one mixed list."""
    transfer = parser.add_argument_group("transfer")
    _add_transport_options(transfer)
    _add_selection_options(transfer)
    _add_upload_options(parser.add_argument_group("upload and sync jobs"))
    _add_pack_and_archive_options(parser.add_argument_group("archive and pack"))
    _add_crypto_options(parser.add_argument_group("crypto"))
    _add_service_options(parser)
