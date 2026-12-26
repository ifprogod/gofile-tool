"""Extended-command schema, selection options, and target parsing."""

import json
import os
import sys
from argparse import Namespace
from importlib.resources import files
from pathlib import Path
from typing import Any, Optional, Protocol, TextIO, TypedDict, Union, cast

from gofile_tool.api.management import OPERATIONS
from gofile_tool.errors import GofileError

COMMANDS = [
    "tree",
    "links",
    "batch",
    "verify",
    "schema",
    "quota",
    "job-reconcile",
    "clean-locks",
    "history",
    "cleanup",
    "daemon",
    "sync",
    "pack-upload",
    "pack-download",
    "archive-upload",
    "archive-download",
    "stream-upload",
    "stream-download",
    "encrypt",
    "decrypt",
    "dedup",
    "cache",
    "clone",
    "pack-inspect",
    "pack-heal",
    "archive-extract",
    "repo",
    "serve",
    "lifecycle",
    "watch",
    "git-lfs",
    "keygen",
    "sign",
    "verify-sig",
    "tui",
    "backup-run",
    "backup-drill",
    "schedule",
    "schedule-recipe",
    "plugin-list",
    "controlplane-user-add",
    "audit-verify",
    "envelope-encrypt",
    "envelope-decrypt",
    "webui",
    "version",
    "env",
    "support-bundle",
    "link-info",
    "update-check",
    *OPERATIONS,
]


NO_TARGET = {
    "version",
    "env",
    "update-check",
    "schema",
    "account",
    "servers",
    "register",
    "reset-token",
    "empty-recycle",
    "quota",
    "job-reconcile",
    "clean-locks",
    "cleanup",
    "stream-upload",
    "keygen",
    "tui",
    "repo",
    "git-lfs",
    "backup-run",
    "backup-drill",
    "schedule",
    "plugin-list",
    "controlplane-user-add",
    "audit-verify",
    "envelope-encrypt",
    "envelope-decrypt",
    "webui",
}


MAX_BATCH_TARGETS = 1_000_000


class _Selection(TypedDict):
    include: Optional[str]
    exclude: Optional[str]
    min_size: int
    max_size: Optional[int]
    max_files: int


class _ExtendedClient(Protocol):
    def walk(self, code: str, *, password: Optional[str]) -> list[dict[str, Any]]:
        """Return every file below `code` as flat records with relative paths."""
        ...

    def download(
        self,
        code: str,
        outdir: Path,
        *,
        workers: int,
        verify: bool,
        password: Optional[str],
        dry_run: bool,
        include: Optional[str],
        exclude: Optional[str],
        min_size: int,
        max_size: Optional[int],
        max_files: int,
        refresh_links: bool = False,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Download a file or folder into `outdir` and return one record per file."""
        ...

    def manage(
        self,
        action: str,
        target: Optional[str],
        *,
        destination: Optional[str],
        value: Any,
        attribute: Optional[str],
        link_id: Optional[str],
        query: Optional[str],
        recursive: bool,
        password: Optional[str] = None,
        created_after: Optional[int] = None,
        created_before: Optional[int] = None,
        delete_after_expiry: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Run one management operation by name, validating its required arguments."""
        ...


def _load_schema() -> dict[str, Any]:
    """Load the bundled JSON schema without adding runtime validation."""
    return cast(
        dict[str, Any], json.loads(files("gofile_tool").joinpath("schema.json").read_text())
    )


def selection_options(args: Namespace) -> _Selection:
    """Return the file-selection options carried by parsed arguments."""
    return {
        "include": args.include,
        "exclude": args.exclude,
        "min_size": args.min_size,
        "max_size": args.max_size,
        "max_files": args.max_files,
    }


def _read_lines(source: TextIO) -> list[str]:
    targets = []
    while True:
        line = source.readline(8193)
        if not line:
            break
        if line.endswith("\n"):
            line = line[:-1]
        if len(line) > 8192:
            raise GofileError("INVALID_INPUT", "Batch line exceeds 8192 characters")
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        targets.append(line)
        if len(targets) > MAX_BATCH_TARGETS:
            raise GofileError("INVALID_INPUT", f"Batch exceeds {MAX_BATCH_TARGETS} targets")
    if not targets:
        raise GofileError("INVALID_INPUT", "Batch contains no targets")
    return targets


def read_targets(filename: Union[str, os.PathLike[str]]) -> list[str]:
    """Read a bounded UTF-8 batch list from a file or `-` (stdin)."""
    if str(filename) == "-":
        return _read_lines(sys.stdin)
    with open(filename, encoding="utf-8") as source:
        return _read_lines(source)
