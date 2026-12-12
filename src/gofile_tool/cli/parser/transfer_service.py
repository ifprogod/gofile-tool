"""Argument definitions for control plane, repository, gateway, and automation commands."""

import argparse


def _add_service_options(transfer: argparse._ActionsContainer) -> None:
    """Control plane, web UI, repository, gateway, lifecycle, watch, LFS, and TUI options."""
    transfer.add_argument(
        "--role",
        choices=("viewer", "operator", "admin"),
        default="viewer",
        help="controlplane-user-add: RBAC role (default viewer)",
    )
    transfer.add_argument(
        "--audit-log",
        help="controlplane-user-add: audit JSONL path (default .gft-controlplane-audit.jsonl)",
    )
    transfer.add_argument(
        "--allow-remote",
        action="store_true",
        help=(
            "webui: permit binding one specific non-loopback address behind a TLS reverse "
            "proxy (requires a strong GFT_WEB_TOKEN; wildcard binds stay refused)"
        ),
    )
    transfer.add_argument(
        "--repo-action",
        choices=("init", "backup", "snapshots", "restore", "check"),
        default="snapshots",
        help="repo: FastCDC backup repository sub-action",
    )
    transfer.add_argument(
        "--snapshot-id",
        default="latest",
        help="repo restore: snapshot identifier or 'latest'",
    )
    transfer.add_argument("--tag", default="", help="repo backup: optional snapshot tag")
    transfer.add_argument(
        "--prune",
        action="store_true",
        help="repo check: delete unreferenced remote chunks (requires --yes)",
    )
    transfer.add_argument(
        "--protocol",
        choices=("http", "webdav", "s3"),
        default="http",
        help="serve: local gateway protocol (http, webdav, or s3)",
    )
    transfer.add_argument(
        "--bind-host",
        default="127.0.0.1",
        help="serve: local interface address (default 127.0.0.1)",
    )
    transfer.add_argument(
        "--port",
        type=int,
        default=8080,
        help="serve: local TCP port (0 selects an ephemeral port)",
    )
    transfer.add_argument(
        "--bucket",
        default="gofile",
        help="serve --protocol s3: virtual bucket name (default gofile)",
    )
    transfer.add_argument(
        "--gateway-auth-env",
        help="serve: env var with Bearer/Basic secret, or S3 ACCESS_KEY:SECRET_KEY",
    )
    transfer.add_argument(
        "--serve-requests",
        type=int,
        default=0,
        help="serve: handle N requests then exit (0 continuous, -1 bind-test only)",
    )
    transfer.add_argument(
        "--lifecycle-action",
        choices=("audit", "keepalive", "heal"),
        default="audit",
        help="lifecycle: expiry & mirror watchdog sub-action",
    )
    transfer.add_argument(
        "--warn-days",
        type=int,
        default=7,
        help="lifecycle audit: warn when expiry is within N days (default 7)",
    )
    transfer.add_argument(
        "--extend-days",
        type=int,
        default=30,
        help="lifecycle keepalive: extend expiry by N days (default 30)",
    )
    transfer.add_argument(
        "--watch-interval",
        type=float,
        default=2.0,
        help="watch/schedule: polling interval in seconds (default 2.0)",
    )
    transfer.add_argument(
        "--max-cycles",
        type=int,
        default=1,
        help="watch/schedule: bounded poll cycles before exit (0 runs continuously)",
    )
    transfer.add_argument(
        "--lfs-mode",
        choices=("config", "transfer"),
        default="config",
        help="git-lfs: print git config snippet or run JSONL custom transfer agent",
    )
    transfer.add_argument(
        "--once",
        action="store_true",
        help=(
            "tui: render one dashboard frame and exit; schedule: run one cycle; "
            "webui: bind test and exit"
        ),
    )
