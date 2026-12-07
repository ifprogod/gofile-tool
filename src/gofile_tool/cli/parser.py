"""Define CLI vocabulary and input policy independently from command execution."""

import argparse
import json
import sys
from typing import NoReturn, Optional, Sequence

from gofile_tool import __version__
from gofile_tool.api.contents import SORT_FIELDS
from gofile_tool.authentication.provider import AUTH_MODES
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.output import HelpStream
from gofile_tool.cli.units import byte_rate, byte_size, duration
from gofile_tool.errors import GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS

ALIASES = {
    "i": "info",
    "ls": "info",
    "dl": "download",
    "up": "upload",
    "rm": "delete",
    "d": "download",
    "u": "upload",
    "reconcile": "job-reconcile",
    "enc": "encrypt",
    "dec": "decrypt",
    "pu": "pack-upload",
    "pd": "pack-download",
    "au": "archive-upload",
    "ad": "archive-download",
    "su": "stream-upload",
    "sd": "stream-download",
    "dd": "dedup",
    "cl": "clone",
    "pi": "pack-inspect",
    "ae": "archive-extract",
    "rp": "repo",
    "sv": "serve",
    "lc": "lifecycle",
    "wt": "watch",
    "kg": "keygen",
    "bj": "backup-run",
    "bd": "backup-drill",
    "sch": "schedule",
    "ui": "webui",
    "encm": "envelope-encrypt",
    "decm": "envelope-decrypt",
}
COMMANDS = [
    "info",
    "download",
    "upload",
    "public",
    "delete",
    "doctor",
    "completion",
    "stop-tor",
    "job-status",
    "guest",
    "login",
]


class Parser(argparse.ArgumentParser):
    def print_help(self, file: Optional[HelpStream] = None) -> None:
        from gofile_tool.cli.output import write_help

        write_help(self.format_help(), file or sys.stdout, no_color="--no-color" in sys.argv)

    def error(self, message: str) -> NoReturn:
        raise GofileError("INVALID_INPUT", message)


def configure_deadline(args: argparse.Namespace) -> None:
    """Keep metadata commands bounded; allow large transfers more time by default."""
    if args.deadline is None:
        command = ALIASES.get(args.cmd, args.cmd)
        args.deadline = (
            7200
            if command
            in (
                "upload",
                "download",
                "batch",
                "sync",
                "pack-upload",
                "pack-download",
                "archive-upload",
                "archive-download",
                "stream-upload",
                "stream-download",
                "repo",
                "serve",
                "watch",
                "backup-run",
                "backup-drill",
                "schedule",
                "webui",
            )
            else 300
        )


def _add_transfer_arguments(parser: Parser) -> None:
    transfer = parser.add_argument_group("transfer")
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
        "--adaptive-rate",
        action="store_true",
        help="enable AIMD congestion-aware worker/request pacing",
    )
    transfer.add_argument(
        "--hash-cache",
        help="sync/watch/lifecycle: SQLite local (dev, inode, size, mtime_ns) hash cache file",
    )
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
        "--archive-compression",
        choices=("gzip", "zstd", "none"),
        default="gzip",
        help="archive-upload: compression codec (gzip, seekable zstd + .gftidx, or none)",
    )
    transfer.add_argument(
        "--member",
        help="archive-extract: relative member path inside seekable .tar.zst + .gftidx",
    )
    transfer.add_argument(
        "--kdf",
        choices=("pbkdf2", "argon2id"),
        default="pbkdf2",
        help="encrypt/archive-upload: AEAD passphrase KDF (pbkdf2 or argon2id)",
    )
    transfer.add_argument(
        "--recipient-pubkey",
        help="encrypt/archive-upload: X25519 recipient public key (hex) for GFTENC02",
    )
    transfer.add_argument(
        "--identity-key-env",
        help="decrypt/archive-download/serve: env var containing X25519 private key (hex)",
    )
    transfer.add_argument(
        "--encrypt-filenames",
        action="store_true",
        help="encrypt: deterministic HMAC-SIV metadata filename encryption",
    )
    transfer.add_argument(
        "--sign-key-env",
        help="sign/pack-upload/repo: env var containing Ed25519 signing private key (hex)",
    )
    transfer.add_argument(
        "--verify-pubkey",
        help="verify-sig/pack-download/pack-inspect/repo: Ed25519 public key (hex)",
    )
    transfer.add_argument(
        "--key-type",
        choices=("x25519", "ed25519"),
        default="x25519",
        help="keygen: asymmetric keypair algorithm (x25519 or ed25519)",
    )
    transfer.add_argument(
        "--recipient",
        action="append",
        default=[],
        help="envelope-encrypt: X25519 recipient public key (repeatable, hex)",
    )
    transfer.add_argument(
        "--passphrase-env",
        action="append",
        default=[],
        help="envelope-encrypt: environment variable holding a passphrase (repeatable)",
    )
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
        help="watch: polling interval in seconds (default 2.0)",
    )
    transfer.add_argument(
        "--max-cycles",
        type=int,
        default=1,
        help="watch: bounded poll cycles before exit (0 runs continuously)",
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
        help="tui: render one dual-pane dashboard frame and exit",
    )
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
        "--limit-rate", "--rate", type=byte_rate, default=0, help="aggregate bytes/sec; 0 unlimited"
    )
    transfer.add_argument("--job-dir", help="private upload job directory outside source")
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
        help="job-reconcile: apply repaired state (saves timestamped backup)",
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
    transfer.add_argument("--max-files", type=int, default=10_000_000)
    transfer.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="plan transfers; upload planning reads local metadata only",
    )


def _add_management_arguments(parser: Parser) -> None:
    management = parser.add_argument_group("management and verification")
    management.add_argument("--destination", help="destination folder ID")
    management.add_argument("--attribute", help="content attribute for set")
    management.add_argument(
        "--value", type=json.loads, help="JSON value (string, boolean, object or array)"
    )
    management.add_argument("--value-file", help="read JSON value from a file instead of argv")
    management.add_argument("--link-id", help="direct-link ID")
    management.add_argument("--query", help="search text")
    management.add_argument("--page", type=int, help="info: page number (default 1)")
    management.add_argument("--page-size", type=int, help="info: items per page (1..1000)")
    management.add_argument("--sort-field", choices=SORT_FIELDS, help="info: listing sort field")
    management.add_argument(
        "--sort-direction", type=int, choices=(-1, 1), help="info: -1 descending, 1 ascending"
    )
    management.add_argument("--content-filter", help="info: server-side substring filter")
    management.add_argument("--max-depth", type=int, help="info: nested metadata depth (1..1024)")
    management.add_argument("--created-after", type=int, help="search: earliest Unix creation time")
    management.add_argument("--created-before", type=int, help="search: latest Unix creation time")
    management.add_argument("--recursive", action="store_true")
    management.add_argument(
        "--private",
        action="store_true",
        help="public: make owned content private again instead of public",
    )
    management.add_argument(
        "--same-name",
        action="store_true",
        help="dedup: match duplicates only when parent path, filename, size, and MD5 all match",
    )
    management.add_argument("--sha256", help="expected SHA-256 for verify")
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
    output.add_argument("--format", choices=["auto", "json", "plain", "rich"], default="auto")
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


def build_parser() -> Parser:
    parser = Parser(
        prog="gft",
        usage="gft COMMAND [TARGET] [OPTIONS]",
        description=(
            "Gofile file transfers and content management\n\n"
            "COMMANDS\n"
            "  Transfer    download (dl, d) · upload (up, u) · sync · watch (wt) · repo (rp)\n"
            "              pack-upload (pu) · pack-download (pd) · archive-upload (au)\n"
            "              archive-download (ad) · archive-extract (ae) · stream-upload (su)\n"
            "              stream-download (sd) · git-lfs · batch · queue (q) · check (ck)\n"
            "  Inspect     info (i, ls) · tree · links · pack-inspect (pi) · verify · quota · tui\n"
            "  Account     guest · login · account · servers\n"
            "  Manage      mkdir · rename · set · copy · clone (cl) · move · import · search\n"
            "              dedup (dd) · lifecycle (lc) · public · delete (rm) · restore · empty-recycle\n"
            "  Links       direct-link · update-link · delete-link · serve (sv)\n"
            "  Crypto      encrypt (enc) · decrypt (dec) · keygen (kg) · sign · verify-sig\n"
            "              envelope-encrypt (encm) · envelope-decrypt (decm)\n"
            "  Backup      backup-run (bj) · backup-drill (bd) · schedule (sch)\n"
            "  Platform    plugin-list · controlplane-user-add · audit-verify · webui (ui)\n"
            "  Local       doctor · job-status · job-reconcile (reconcile) · clean-locks\n"
            "              skill (sk) · schema · completion · profile · commands · examples\n"
            "  Legacy      stop-tor (removed; reports an error)\n\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "QUICK START\n"
            "  gft doctor --local             Offline readiness checks\n"
            "  gft dl CODE -o downloads       Download authorized content\n"
            "  gft upload ./photos --recursive --dry-run --json\n\n"
            "PROFILES\n"
            "  gft profile init               Create editable JSON profiles\n"
            "  gft ck -p weekly -x            Run saved checks with explicit consent\n"
            "  -p NAME / --config FILE        Profile options, CLI flags win\n\n"
            "HELP & OUTPUT\n"
            "  gft help COMMAND               Focused flags and examples\n"
            "  --format rich|plain|json        Choose presentation\n"
            "  --json                         Full machine-readable results\n"
            "  --no-color / NO_COLOR           Disable color\n\n"
            "Executables: gft, gofile-tool, gf · MCP: gft-mcp"
        ),
    )
    parser.add_argument("-V", "--version", action="version", version="gft " + __version__)
    parser.add_argument(
        "cmd",
        metavar="COMMAND",
        choices=COMMANDS + EXTENDED_COMMANDS + list(ALIASES),
        help="operation; see command groups above",
    )
    parser.add_argument(
        "target", metavar="TARGET", nargs="?", help="content ID, path or command target"
    )
    _add_transfer_arguments(parser)
    _add_management_arguments(parser)
    _add_authentication_arguments(parser)
    _add_limit_arguments(parser)
    _add_output_arguments(parser)
    from gofile_tool.cli.presentation import add_display_arguments

    add_display_arguments(parser)
    return parser


def supplied_option_dests(
    parser: argparse.ArgumentParser, argv: Optional[Sequence[str]]
) -> set[str]:
    """Return the dests of options explicitly present in `argv`.

    Defaults are irrelevant here: only flags the caller actually typed can be
    rejected as unused by a command.
    """
    tokens = list(sys.argv[1:] if argv is None else argv)
    by_flag: dict[str, argparse.Action] = {}
    for action in parser._actions:
        for flag in action.option_strings:
            by_flag[flag] = action
    supplied: set[str] = set()
    index = 0
    while index < len(tokens):
        arg = tokens[index]
        index += 1
        if arg == "--":
            break
        if not arg.startswith("-") or arg == "-":
            continue
        flag, equals, _value = arg.partition("=")
        found = by_flag.get(flag)
        if found is None:
            continue
        supplied.add(found.dest)
        if equals or found.nargs in (0, argparse.SUPPRESS):
            continue
        if found.nargs in (None, 1):
            index += 1
        elif found.nargs == "?":
            if index < len(tokens) and not tokens[index].startswith("-"):
                index += 1
        else:
            while index < len(tokens) and not tokens[index].startswith("-"):
                index += 1
    return supplied


def command_help_text(command: str) -> str:
    """Return focused help while preserving the parser module's import contract."""
    from gofile_tool.cli.command_help import command_help_text as render_command_help

    return render_command_help(command)


def _help_example(command: str) -> str:
    """Return the standard example for a command."""
    from gofile_tool.cli.command_help import _help_example as command_example

    return command_example(command)


def help_text_for_argv(argv: list[str]) -> Optional[str]:
    """Recognize `gft help COMMAND` and `gft COMMAND --help` before global parsing."""
    commands = set(COMMANDS + EXTENDED_COMMANDS + list(ALIASES))
    if argv and argv[0] == "help":
        if len(argv) == 1 or argv[1:] in (["-h"], ["--help"]):
            return build_parser().format_help()
        if len(argv) != 2:
            raise GofileError("INVALID_INPUT", "Use `gft help COMMAND` with exactly one command")
        return command_help_text(argv[1])
    if argv and argv[0] in commands and any(arg in ("-h", "--help") for arg in argv[1:]):
        return command_help_text(argv[0])
    return None
