"""Shared constants and repository open/verify logic for the FastCDC layout."""

import json
from typing import Any

from gofile_tool.errors import GofileError

from .objects import _list_folder_all, _read_remote_bytes

REPO_CONFIG_NAME = "gft-repo.json"


OBJECTS_DIR_NAME = "objects"


SNAPSHOTS_DIR_NAME = "snapshots"


CHUNK_SUFFIX = ".blk"


SNAPSHOT_SUFFIX = ".snap.json"


DEFAULT_MIN_CHUNK = 64 * 1024


DEFAULT_AVG_CHUNK = 256 * 1024


DEFAULT_MAX_CHUNK = 1024 * 1024


MAX_REPO_WORKERS = 128


def _open_or_verify_repo(
    client: Any, folder_id: str, end: float
) -> tuple[dict[str, Any], str, str, dict[str, dict[str, Any]]]:
    dirs, files = _list_folder_all(client, folder_id, end)
    cfg_item = files.get(REPO_CONFIG_NAME)
    if cfg_item is None or OBJECTS_DIR_NAME not in dirs or SNAPSHOTS_DIR_NAME not in dirs:
        raise GofileError(
            "NOT_FOUND",
            "Target folder is not an initialized gft repository; run `gft repo init` first",
        )
    cfg = json.loads(_read_remote_bytes(client, cfg_item, end).decode("utf-8"))
    if not isinstance(cfg, dict) or cfg.get("repo_version") != 1:
        raise GofileError("SCHEMA_ERROR", "Unsupported gft-repo.json version")
    return cfg, dirs[OBJECTS_DIR_NAME], dirs[SNAPSHOTS_DIR_NAME], files
