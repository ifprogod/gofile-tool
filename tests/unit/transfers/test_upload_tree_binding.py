"""Job binding: canonical JSON is hashed piecewise and stays identical to `json.dumps`."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from gofile_tool.transfers.upload_tree.prepare import _STREAMED_ENTRIES, _feed_canonical


def _piecewise(value: object) -> str:
    digest = hashlib.sha256()
    _feed_canonical(digest, value, json.JSONEncoder(sort_keys=True).encode)
    return digest.hexdigest()


def _one_shot(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _records(count: int) -> list[dict[str, Any]]:
    return [
        {
            "ok": True,
            "planned": True,
            "name": f"f{index:04d}.bin",
            "path": f"d{index % 3}/f{index:04d}.bin",
            "file": f"d{index % 3}/f{index:04d}.bin",
            "size": index,
            "source_identity": {"device": 1, "inode": index, "mtime_ns": 2, "ctime_ns": 3},
        }
        for index in range(count)
    ]


@pytest.mark.parametrize(
    "value",
    [
        None,
        1,
        "plain",
        {},
        [],
        {"b": "x", "a": "ünï", "c": [1, 2]},
        [1, "two", None, True, 1.5],
        # Containers at and just past the streaming threshold.
        list(range(_STREAMED_ENTRIES)),
        list(range(_STREAMED_ENTRIES + 1)),
        {f"k{index}": index for index in range(_STREAMED_ENTRIES + 1)},
        # A large dict whose values are all small is still encoded in one call.
        {f"k{index}": {"md5": "m", "sha256": "s"} for index in range(_STREAMED_ENTRIES + 1)},
        # Walked containers: lists and dicts that hold a large container.
        {"files": _records(_STREAMED_ENTRIES + 1), "total": _STREAMED_ENTRIES + 1},
        {"hashes": {r["path"]: {"sha256": "s", "md5": "m"} for r in _records(70)}, "plan": {}},
        [[0] * (_STREAMED_ENTRIES + 1), 1],
        {"a": {"b": {"c": [0] * (_STREAMED_ENTRIES + 1)}}},
        [_records(2), _records(_STREAMED_ENTRIES + 1), {"deep": {"files": _records(70)}}],
        {f'k"\\{index}': "line\nbreak \\ \u2028" for index in range(_STREAMED_ENTRIES + 1)},
        [1.5, 2.0, -3, False, None, "s"] * (_STREAMED_ENTRIES // 6 + 1),
    ],
)
def test_piecewise_binding_matches_json_dumps(value: object) -> None:
    assert _piecewise(value) == _one_shot(value)
