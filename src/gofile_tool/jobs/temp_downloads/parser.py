"""Argument parser for the temporary-download worker."""

import argparse
import os
from pathlib import Path

from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.cli.vocabulary import FrontendParser

from .common import MAX_COMBINED_WORKERS, MAX_JOBS, MAX_WORKERS


def _default_lock_dir() -> Path:
    """Lock dir under ``XDG_CACHE_HOME`` when absolute, else ``~/.cache``."""
    xdg = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".cache"
    return base / "gofile-tool" / "download-checks"


def _parser() -> FrontendParser:
    parser = FrontendParser(
        prog="gft check",
        description="Download authorized content, verify it, then remove only this run's temporary payloads.",
        epilog=(
            "Default: offline preview. Execution requires --execute and an explicit byte budget "
            "or --unlimited. No retention guarantee."
        ),
    )
    parser.add_argument("list_file", help="UTF-8 codes/URLs, one per line; up to 1000000 entries")
    parser.add_argument(
        "-n",
        "--dry-run",
        dest="execute",
        action="store_false",
        default=argparse.SUPPRESS,
        help="offline preview; override an earlier execute flag",
    )
    parser.add_argument(
        "-x", "--execute", action="store_true", help="opt in to actual network downloads"
    )
    budget = parser.add_mutually_exclusive_group()
    budget.add_argument(
        "-b",
        "--budget",
        "--max-bytes",
        dest="max_bytes",
        type=byte_size,
        help="shared admitted payload budget in bytes",
    )
    budget.add_argument(
        "-U", "--unlimited", action="store_true", help="explicitly accept no payload byte ceiling"
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        help=f"simultaneous links, 1..{MAX_JOBS}; default sequential",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=4,
        help=f"parallel files per link, 1..{MAX_WORKERS}; jobs*workers <={MAX_COMBINED_WORKERS}",
    )
    parser.add_argument(
        "--temp-root",
        type=Path,
        help="existing parent for private run directories; defaults to OS temp",
    )
    parser.add_argument(
        "--lock-dir",
        type=Path,
        default=_default_lock_dir(),
        help="private persistent directory; same directory prevents overlapping runs",
    )
    parser.add_argument(
        "--min-free-bytes",
        type=byte_size,
        default=64 * 1024 * 1024,
        help="free-space safety margin, default 64 MiB",
    )
    parser.add_argument(
        "--rate",
        "--limit-rate",
        dest="limit_rate",
        type=byte_rate,
        default=0,
        help="shared payload bytes/sec, 0 unlimited",
    )
    parser.add_argument(
        "--deadline",
        type=duration,
        default=7200,
        help="cooperative whole-run seconds, default 7200",
    )
    parser.add_argument(
        "-t", "--timeout", type=duration, default=30, help="per-request seconds, default 30"
    )
    parser.add_argument(
        "-r", "--retries", type=int, default=2, help="retry attempts per target, default 2"
    )
    parser.add_argument(
        "--token-file", help="private existing account token; otherwise GOFILE_TOKEN"
    )
    parser.add_argument(
        "--password-env", help="name of environment variable for a shared content password"
    )
    parser.add_argument(
        "--auth-mode",
        choices=("browser", "quickjs", "auto", "api"),
        default="auto",
        help="credential source: browser cookie, quickjs replay, auto probe, or api",
    )
    parser.add_argument("--proxy", help="HTTP(S) proxy URL")
    parser.add_argument(
        "--refresh-links",
        action="store_true",
        help="ignore cached direct links and request fresh ones",
    )
    parser.add_argument("--no-verify", action="store_true", help="explicit size-only verification")
    parser.add_argument(
        "--verify",
        dest="no_verify",
        action="store_false",
        default=argparse.SUPPRESS,
        help="enable hash verification (override a profile)",
    )
    parser.add_argument(
        "--continue-on-error",
        dest="fail_fast",
        action="store_false",
        default=argparse.SUPPRESS,
        help="continue after target failures (override a profile)",
    )
    parser.add_argument(
        "--forward",
        dest="reverse",
        action="store_false",
        default=argparse.SUPPRESS,
        help="use input order (override a profile)",
    )
    parser.add_argument("--include", help="relative-path glob to include")
    parser.add_argument("--exclude", help="relative-path glob to exclude")
    parser.add_argument("--min-size", type=byte_size, default=0, help="minimum bytes")
    parser.add_argument("--max-size", type=byte_size, help="maximum bytes")
    parser.add_argument(
        "--max-files", type=int, default=10_000_000, help="selection limit per link"
    )
    parser.add_argument(
        "--format",
        choices=("auto", "json", "plain", "rich"),
        default="json",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    parser.add_argument(
        "--json", action="store_true", help="machine-readable JSON, overrides --format"
    )
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    parser.add_argument(
        "--offset", type=int, default=0, help="skip N unique targets before selection"
    )
    parser.add_argument("--take", type=int, help="process at most N unique targets after offset")
    parser.add_argument("--reverse", action="store_true", help="reverse selected target order")
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="cancel cooperatively after a target fails; parallel in-flight work may finish",
    )
    parser.add_argument(
        "--report", type=Path, help="create-only private JSON report; never overwrite"
    )
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    parser.usage = "gft check [LIST_FILE] [-p PROFILE] [OPTIONS]"
    groups = {
        "execution and budget": {
            "execute",
            "max_bytes",
            "unlimited",
            "jobs",
            "workers",
            "fail_fast",
        },
        "target selection": {
            "offset",
            "take",
            "reverse",
            "include",
            "exclude",
            "min_size",
            "max_size",
            "max_files",
        },
        "storage and verification": {
            "temp_root",
            "min_free_bytes",
            "lock_dir",
            "no_verify",
            "refresh_links",
        },
        "network and credentials": {
            "limit_rate",
            "deadline",
            "timeout",
            "retries",
            "token_file",
            "password_env",
            "auth_mode",
            "proxy",
        },
        "reports": {"format", "no_color", "report", "json"},
    }
    for title, destinations in groups.items():
        group = parser.add_argument_group(title)
        for action in parser._actions:
            if action.dest in destinations:
                parser._optionals._group_actions.remove(action)
                group._group_actions.append(action)
    # One paragraph of operating notes, then the copy-pasteable example on its own last line.
    parser.epilog = (
        str(parser.epilog)
        + " Profile: gft profile init; gft ck -p weekly -x. Units: 10GiB, 5MiB/s, 2h.\n"
        + "Example: gft check ./codes.txt -x --max-bytes 2GiB --json"
    )
    return parser
