"""Shared option groups: management, authentication, limits, and output."""

import argparse
import json

from gofile_tool.api.contents import SORT_FIELDS
from gofile_tool.authentication.provider import AUTH_MODES
from gofile_tool.cli.units import duration

from .spec import Parser


def _add_management_arguments(parser: Parser) -> None:
    management = parser.add_argument_group("management and verification")
    management.add_argument("--destination", help="destination folder ID")
    management.add_argument("--attribute", help="content attribute for set")
    management.add_argument(
        "--value", type=json.loads, help="JSON value (string, boolean, object or array)"
    )
    management.add_argument("--value-file", help="read JSON value from a file instead of argv")
    management.add_argument("--link-id", help="direct-link ID")
    management.add_argument(
        "--email", help="register: email address for a passwordless sign-in link"
    )
    management.add_argument(
        "--delete-after-expiry",
        action="store_true",
        help="set expiry: recursively delete after access expires (Premium option)",
    )
    management.add_argument("--query", help="search text")
    management.add_argument("--page", type=int, help="info: page number (default 1)")
    management.add_argument("--page-size", type=int, help="info: items per page (1..1000)")
    management.add_argument("--sort-field", choices=SORT_FIELDS, help="info: listing sort field")
    management.add_argument(
        "--sort-direction", type=int, choices=(-1, 1), help="info: -1 descending, 1 ascending"
    )
    management.add_argument("--content-filter", help="info: server-side substring filter")
    management.add_argument("--max-depth", type=int, help="info: nested metadata depth (1..16)")
    management.add_argument("--created-after", type=int, help="search: earliest Unix creation time")
    management.add_argument("--created-before", type=int, help="search: latest Unix creation time")
    management.add_argument(
        "--recursive",
        action="store_true",
        help="walk subfolders recursively (tree, links, delete and sync-style commands)",
    )
    management.add_argument(
        "--private",
        action="store_true",
        help="public: change the selected owned content's public attribute to false",
    )
    management.add_argument(
        "--same-name",
        action="store_true",
        help="dedup: match duplicates only when parent path, filename, size, and MD5 all match",
    )
    management.add_argument(
        "--against-cache",
        action="store_true",
        help="dedup: report which local PATHs match blobs previously downloaded into the cache",
    )
    management.add_argument(
        "--sha256", help="verify: expected SHA-256; history: SHA-256 digest to look up"
    )
    management.add_argument(
        "--strict",
        action="store_true",
        help="fail with UNSAFE_PATH instead of skipping remote entries whose names are unsafe",
    )


def _add_authentication_arguments(parser: Parser) -> None:
    auth = parser.add_argument_group("authentication and routing")
    auth.add_argument("--token-file", metavar="FILE", help="read a private account token file")
    auth.add_argument(
        "--token-pool",
        metavar="FILE",
        help="read a private multi-token pool file for 429 rotation and pooled quota",
    )
    auth.add_argument(
        "--token-keyring",
        metavar="SPEC",
        help="read account token from OS keyring ('service:account' or 'account')",
    )
    auth.add_argument(
        "--token-stdin",
        action="store_true",
        help="read one private token line from stdin; for installed CLI entrypoints only",
    )
    auth.add_argument("--proxy", help="exclusive proxy for both control and data")
    auth.add_argument(
        "--local", action="store_true", help="doctor: offline preflight, no credentials or network"
    )
    auth.add_argument(
        "--diff",
        metavar="FILE",
        help=(
            "env: compare the current configuration with a support-bundle environment.json "
            "(or the bundle directory that holds one)"
        ),
    )
    auth.add_argument(
        "--fix-plan",
        action="store_true",
        help="doctor --local: add the concrete commands that would resolve each failing check",
    )
    auth.add_argument(
        "--diagnostic-file", help="doctor --local: create-only private JSON diagnostic file"
    )
    auth.add_argument(
        "--network-only",
        action="store_true",
        help="with doctor: probe fixed HTTPS endpoints without creating an account",
    )
    auth.add_argument(
        "--network-strict",
        action="store_true",
        help="with doctor --network-only: exit 4 if any endpoint is unreachable",
    )
    auth.add_argument(
        "--auth-mode",
        choices=list(AUTH_MODES),
        default="auto",
        help="website-token provider for content reads (default: auto = QuickJS, then Chromium)",
    )
    auth.add_argument("--password-env", help="environment variable containing folder password")
    auth.add_argument(
        "--export-token",
        metavar="FILE",
        help="private credential file, create-only unless --force",
    )
    auth.add_argument(
        "--force",
        action="store_true",
        help="allow --export-token to overwrite an existing file (0600 kept)",
    )
    auth.add_argument(
        "--browser-no-sandbox",
        action="store_true",
        help="explicitly disable Chromium sandbox ONLY in an already isolated container",
    )
    auth.add_argument("--no-tor", action="store_true", help=argparse.SUPPRESS)


def _add_limit_arguments(parser: Parser) -> None:
    limits = parser.add_argument_group("timeouts and retries")
    limits.add_argument("-t", "--timeout", type=duration, default=30, help="per HTTP call, seconds")
    limits.add_argument(
        "--deadline",
        type=duration,
        default=None,
        help="CLI hard deadline in seconds (default: 7200 transfers, 300 other commands)",
    )
    limits.add_argument(
        "-r",
        "--retries",
        type=int,
        default=2,
        help=(
            "retries, 0..100: GETs, uploads rejected with 429/5xx or never sent, "
            "and guest creation with --retry-guest; ambiguous mutations are not replayed"
        ),
    )
    limits.add_argument(
        "--retry-guest",
        action="store_true",
        help="also replay guest account creation after a retryable failure (may create extra guests)",
    )


def _add_output_arguments(parser: Parser) -> None:
    output = parser.add_argument_group("output")
    output.add_argument(
        "--json", action="store_true", help="one versioned JSON document; no spinner"
    )
    output.add_argument(
        "--format",
        choices=["auto", "json", "plain", "rich"],
        default="auto",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    output.add_argument("--no-color", action="store_true", help="disable ANSI color")
    output.add_argument(
        "--lang", choices=["en", "vi"], help="message language (default: GFT_LANG or en)"
    )
    output.add_argument(
        "--webhook-url",
        help="emit signed JSON completion event to HTTPS/HTTP webhook endpoint",
    )
    output.add_argument(
        "--webhook-secret-env",
        help="environment variable containing HMAC-SHA256 secret for --webhook-url",
    )
