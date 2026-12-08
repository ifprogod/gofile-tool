"""Client dedup preview/apply and server-side clone against a fake remote."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool import Gofile


def test_dedup_preview_apply_and_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    # 2. Progress callback via BandwidthLimiter / Gofile
    progress_events: list[tuple[int, int]] = []
    client = Gofile(
        token="owner-tok",
        auth_mode="api",
        progress_callback=lambda chunk, total: progress_events.append((chunk, total)),
    )

    # 3. Remote deduplication (preview + apply) and server-side cloud clone
    deleted_batches: list[list[str]] = []

    def fake_info(code: str, **kw: Any) -> dict[str, Any]:
        if code == "SHARE99":
            return {"data": {"id": "resolvedUuid99", "type": "folder", "name": "shared-pack"}}
        return {
            "data": {
                "id": code,
                "type": "folder",
                "children": {
                    "f-old": {
                        "id": "f-old",
                        "name": "a.bin",
                        "type": "file",
                        "size": 100,
                        "md5": "deadbeef",
                        "createTime": 10,
                    },
                    "f-dup1": {
                        "id": "f-dup1",
                        "name": "copy_a.bin",
                        "type": "file",
                        "size": 100,
                        "md5": "DEADBEEF",
                        "createTime": 20,
                    },
                    "f-uniq": {
                        "id": "f-uniq",
                        "name": "b.bin",
                        "type": "file",
                        "size": 50,
                        "md5": "cafebabe",
                        "createTime": 30,
                    },
                },
            },
            "metadata": {"hasNextPage": False},
        }

    client.info = fake_info  # type: ignore[method-assign]
    client.delete = lambda ids: deleted_batches.append(list(ids)) or {"ok": True}  # type: ignore[method-assign]
    client.manage = lambda action, target, **kw: {  # type: ignore[method-assign]
        "status": "ok",
        "action": action,
        "target": target,
        "dest": kw.get("destination"),
    }

    preview = client.dedup("folderRoot1", recursive=True, apply=False)
    assert preview["duplicate_groups"] == 1
    assert preview["duplicate_files"] == 1
    assert preview["reclaimable_bytes"] == 100
    assert deleted_batches == []

    applied = client.dedup("folderRoot1", recursive=True, apply=True)
    assert applied["deleted_files"] == 1
    assert deleted_batches == [["f-dup1"]]

    cloned = client.clone("https://gofile.io/d/SHARE99", "destFolder88")
    assert cloned["ok"] is True and cloned["resolved_id"] == "resolvedUuid99"
    client.close()
