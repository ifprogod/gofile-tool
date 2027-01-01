"""`gft state` — read-only inventory of the local state this tool keeps on disk.

The command answers one question before an operator runs `cleanup`, `queue drain`, `cache`, or
`clean-locks`: what is actually there? It opens no client, reads no token, and creates nothing, so
it is safe on a machine that has never logged in.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

from gofile_tool.cli.output import emit, empty_envelope, output_mode
from gofile_tool.cli.parser.help_format import GftHelpFormatter
from gofile_tool.cli.presentation import add_display_arguments, display_options
from gofile_tool.errors import GofileError
from gofile_tool.policy import POLICY_FILENAME

#: Walking stops here so a mistaken root (for example `$HOME`) cannot turn an inspection into a
#: full-filesystem scan. The report says the walk was truncated instead of pretending it finished.
MAX_ENTRIES = 200_000


class _StateParser(argparse.ArgumentParser):
    formatter_class = GftHelpFormatter

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `argparse.ArgumentParser.__init__` copies `formatter_class` onto the instance, so a
        # class attribute alone would be ignored; inject it before the base constructor runs.
        kwargs.setdefault("formatter_class", GftHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        """Reject invalid arguments with a fixed hint instead of echoing argv."""

        raise GofileError(
            "INVALID_INPUT", "Invalid gft state arguments; run `gft state --help` for usage"
        )


def _default_job_dir() -> Path:
    """Return `$XDG_STATE_HOME/gofile-tool/jobs` (or the home fallback)."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "gofile-tool" / "jobs"


def _default_policy_dir() -> Path:
    """Return the directory a policy file would live in when none is configured."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "gofile-tool"


def _default_lock_dir() -> Path:
    """Return the download `check` lock directory under the cache root."""
    base = os.environ.get("XDG_CACHE_HOME", "")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".cache"
    return root / "gofile-tool" / "download-checks"


def state_parser() -> argparse.ArgumentParser:
    """Build the `gft state` parser."""
    parser = _StateParser(
        prog="gft state",
        description="Read-only inventory of local state: journals, queues, locks, caches, config.",
        epilog="Example: gft state --queue-dir ./queue --json",
    )
    parser.add_argument("--job-dir", help="upload job journal directory to inspect")
    parser.add_argument("--queue-dir", help="persistent download queue directory to inspect")
    parser.add_argument(
        "--lock-dir", help="lock directory to inspect (default: cache download-checks)"
    )
    parser.add_argument("--cache-dir", help="content-addressed blob cache directory to inspect")
    parser.add_argument(
        "--format",
        choices=("auto", "json", "plain", "rich"),
        default="auto",
        help="terminal presentation; auto picks rich on a TTY and JSON otherwise",
    )
    parser.add_argument("--json", action="store_true", help="print the stable JSON envelope")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    add_display_arguments(parser)
    return parser


def _roots(args: argparse.Namespace) -> list[tuple[str, Path]]:
    """Return `(kind, path)` pairs in a stable order, using configured or default paths."""
    from gofile_tool.cache.store import cache_root
    from gofile_tool.cli.profiles.model import default_path
    from gofile_tool.plugins.store import allowlist_path
    from gofile_tool.policy import policy_path

    roots: list[tuple[str, Path]] = [
        ("journals", Path(args.job_dir) if args.job_dir else _default_job_dir()),
        ("locks", Path(args.lock_dir) if args.lock_dir else _default_lock_dir()),
        ("cache", Path(args.cache_dir) if args.cache_dir else Path(cache_root())),
        ("profiles", Path(default_path())),
        ("plugins", Path(allowlist_path())),
    ]
    if args.queue_dir:
        roots.insert(1, ("queue", Path(args.queue_dir)))
    # `policy_path()` returns None when no policy file is configured; there is nothing to size
    # then, so the root is reported as absent instead of pointing at the working directory.
    policy = policy_path()
    roots.append(("policy", Path(policy) if policy else _default_policy_dir() / POLICY_FILENAME))
    return [(kind, path.expanduser()) for kind, path in roots]


def _walk(path: Path) -> dict[str, Any]:
    """Count regular files, total bytes, and the newest modification time under `path`."""
    entries = 0
    size = 0
    newest: float | None = None
    truncated = False
    symlinks = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            children = list(os.scandir(current))
        except OSError:
            continue
        for child in children:
            if entries >= MAX_ENTRIES:
                truncated = True
                stack.clear()
                break
            if child.is_symlink():
                # A symlink is reported, never followed: it may point anywhere.
                symlinks += 1
                continue
            entries += 1
            if child.is_dir(follow_symlinks=False):
                stack.append(Path(child.path))
                continue
            try:
                info = child.stat(follow_symlinks=False)
            except OSError:
                continue
            size += info.st_size
            newest = info.st_mtime if newest is None else max(newest, info.st_mtime)
    return {
        "entries": entries,
        "bytes": size,
        "newest": newest,
        "truncated": truncated,
        "symlinks": symlinks,
    }


def _describe(kind: str, path: Path) -> dict[str, Any]:
    """Describe one root without following links or creating anything."""
    described: dict[str, Any] = {
        "kind": kind,
        "path": str(path),
        "exists": path.exists(),
        "symlink": path.is_symlink(),
        "entries": 0,
        "bytes": 0,
        "newest": None,
        "truncated": False,
        "symlinks": 0,
    }
    if not described["exists"] or described["symlink"]:
        return described
    if path.is_dir():
        described.update(_walk(path))
    else:
        info = path.stat()
        described.update(entries=1, bytes=info.st_size, newest=info.st_mtime)
    return described


def state_report(args: argparse.Namespace) -> dict[str, Any]:
    """Return the inventory of every local state root this run would touch."""
    roots = [_describe(kind, path) for kind, path in _roots(args)]
    return {
        "network_access": False,
        "roots": roots,
        "totals": {
            "roots": len(roots),
            "missing": sum(1 for root in roots if not root["exists"]),
            "entries": sum(int(root["entries"]) for root in roots),
            "bytes": sum(int(root["bytes"]) for root in roots),
            "truncated": any(bool(root["truncated"]) for root in roots),
        },
    }


def human_bytes(count: int) -> str:
    """Format a byte count the way an operator reads it in a terminal."""
    value = float(count)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


def _render(report: dict[str, Any], stream: Any) -> None:
    """Print the inventory as a terminal table."""
    stream.write(f"{'KIND':10}  {'ENTRIES':>8}  {'SIZE':>10}  PATH\n")
    for root in report["roots"]:
        state = "missing" if not root["exists"] else human_bytes(int(root["bytes"]))
        stream.write(
            f"{str(root['kind']):10}  {int(root['entries']):>8}  {state:>10}  {root['path']}\n"
        )
    totals = report["totals"]
    suffix = "; walk truncated" if totals["truncated"] else ""
    stream.write(
        f"{totals['roots']} root(s); {totals['missing']} missing; "
        f"{totals['entries']} entry(ies); {human_bytes(int(totals['bytes']))}{suffix}\n"
    )


def state_main(argv: Sequence[str]) -> int:
    """Run `gft state`, print its envelope, and return the exit code."""
    args = state_parser().parse_args(argv)
    envelope = empty_envelope()
    envelope["command"] = "state"
    try:
        envelope.update(ok=True, data=state_report(args))
        code = 0
    except (GofileError, OSError) as exc:
        err = (
            exc
            if isinstance(exc, GofileError)
            else GofileError("FILESYSTEM_ERROR", str(exc.strerror or exc))
        )
        envelope["error"] = err.as_dict()
        code = err.exit_code
    mode = output_mode(args)
    if mode in ("rich", "plain") and envelope["ok"]:
        _render(envelope["data"], sys.stdout)
        return code
    emit(envelope, mode, args.no_color, **display_options(args))
    return code
