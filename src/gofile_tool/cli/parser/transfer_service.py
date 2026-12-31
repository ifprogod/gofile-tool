"""Argument definitions for control plane, repository, gateway, and automation commands."""

from gofile_tool.cli.units import duration

from .spec import Parser


def _add_service_options(parser: Parser) -> None:
    """Repository, serve/control-plane, and scheduled-automation options."""
    repo = parser.add_argument_group("repo and backup")
    repo.add_argument(
        "--repo-action",
        choices=("init", "backup", "snapshots", "restore", "check"),
        default="snapshots",
        help="repo: FastCDC backup repository sub-action",
    )
    repo.add_argument(
        "--snapshot-id",
        default="latest",
        help="repo restore: snapshot identifier or 'latest'",
    )
    repo.add_argument("--tag", default="", help="repo backup: optional snapshot tag")
    repo.add_argument(
        "--prune",
        action="store_true",
        help="repo check: delete unreferenced remote chunks (requires --yes)",
    )
    serve = parser.add_argument_group("serve and controlplane")
    serve.add_argument(
        "--role",
        choices=("viewer", "operator", "admin"),
        default="viewer",
        help="controlplane-user-add: RBAC role (default viewer)",
    )
    serve.add_argument(
        "--audit-log",
        help="controlplane-user-add: audit JSONL path (default .gft-controlplane-audit.jsonl)",
    )
    serve.add_argument(
        "--allow-remote",
        action="store_true",
        help=(
            "webui: permit binding one specific non-loopback address behind a TLS reverse "
            "proxy (requires a strong GFT_WEB_TOKEN; wildcard binds stay refused)"
        ),
    )
    serve.add_argument(
        "--protocol",
        choices=("http", "webdav", "s3"),
        default="http",
        help="serve: local gateway protocol (http, webdav, or s3)",
    )
    serve.add_argument(
        "--bind-host",
        default="127.0.0.1",
        help="serve: local interface address (default 127.0.0.1)",
    )
    serve.add_argument(
        "--port",
        type=int,
        default=8080,
        help="serve: local TCP port (0 selects an ephemeral port)",
    )
    serve.add_argument(
        "--bucket",
        default="gofile",
        help="serve --protocol s3: virtual bucket name (default gofile)",
    )
    serve.add_argument(
        "--gateway-auth-env",
        help="serve: env var with Bearer/Basic secret, or S3 ACCESS_KEY:SECRET_KEY",
    )
    serve.add_argument(
        "--serve-requests",
        type=int,
        default=0,
        help="serve: handle N requests then exit (0 continuous, -1 bind-test only)",
    )
    serve.add_argument(
        "--mount",
        default=None,
        help=(
            "serve: mount the gateway on this local directory through rclone and stay in the "
            "foreground until it exits (requires rclone; webdav protocol only)"
        ),
    )
    serve.add_argument(
        "--rclone-arg",
        action="append",
        default=None,
        help="serve --mount: extra argv passed to rclone, repeatable (e.g. --rclone-arg=--vfs-cache-mode=writes)",
    )
    serve.add_argument(
        "--bind-test",
        action="store_true",
        help="serve: bind the port, report the endpoint, and exit (same as --serve-requests -1)",
    )
    automation = parser.add_argument_group("automation (lifecycle, watch, git-lfs, tui)")
    automation.add_argument(
        "--lifecycle-action",
        choices=("audit", "keepalive", "heal"),
        default="audit",
        help="lifecycle: expiry & mirror watchdog sub-action",
    )
    automation.add_argument(
        "--warn-days",
        type=int,
        default=7,
        help="lifecycle audit: warn when expiry is within N days (default 7)",
    )
    automation.add_argument(
        "--extend-days",
        type=int,
        default=30,
        help="lifecycle keepalive: extend expiry by N days (default 30)",
    )
    automation.add_argument(
        "--watch-interval",
        type=float,
        default=2.0,
        help="watch/schedule: polling interval in seconds (default 2.0)",
    )
    automation.add_argument(
        "--max-cycles",
        type=int,
        default=1,
        help="watch/schedule: bounded poll cycles before exit (0 runs continuously)",
    )
    automation.add_argument(
        "--lfs-mode",
        choices=("config", "transfer"),
        default="config",
        help="git-lfs: print git config snippet or run JSONL custom transfer agent",
    )
    automation.add_argument(
        "--config-file",
        dest="config_file",
        help=("daemon run/schedule-recipe daemon: path to the .json/.toml daemon configuration"),
    )
    automation.add_argument(
        "--platform",
        choices=("systemd", "launchd", "windows"),
        default="systemd",
        help="schedule-recipe: unit format to render (default systemd)",
    )
    automation.add_argument(
        "--every",
        type=duration,
        help="schedule-recipe: run every DURATION (e.g. 15m, 2h); overrides the recipe default",
    )
    automation.add_argument(
        "--at",
        help="schedule-recipe: run daily at 24h HH:MM (mutually exclusive with --every)",
    )
    automation.add_argument(
        "--unit-name",
        help="schedule-recipe: generated unit/task name (default gft-RECIPE)",
    )
    automation.add_argument(
        "--local-dir",
        help="schedule-recipe sync-mirror: local directory the scheduled sync watches",
    )
    automation.add_argument(
        "--once",
        action="store_true",
        help=(
            "tui: render one dashboard frame and exit; schedule: run one cycle; "
            "webui: bind test and exit"
        ),
    )
