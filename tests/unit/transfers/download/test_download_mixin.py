"""DownloadMixin: dry-run listing, link refresh, and name collisions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from tests.support.repo_client import DirectUnpackClient, FakeResp


def test_download_mixin_dry_run_refresh_and_collision(tmp_path: Path) -> None:
    client = DirectUnpackClient()
    client.retries = 0
    src = tmp_path / "d.bin"
    src.write_bytes(b"download-me" * 100)
    client.upload(src, folder_id="root1")

    out = tmp_path / "dl"
    planned = client.download("root1", out, dry_run=True)
    assert planned and planned[0]["planned"] is True

    # The first request is answered with 401 so the refresh callback runs.
    file_url = next(str(entry["link"]) for entry in client.folders["root1"]["children"].values())
    state = {"first": True}

    def _unauthorized(url: str, headers: dict[str, str], kw: dict[str, Any]) -> Any:
        if url == file_url and state["first"]:
            state["first"] = False
            return FakeResp(401, b"", {})
        return None

    client.get_hook = _unauthorized
    res = client.download("root1", out, refresh_links=True)
    assert res and res[0]["ok"] is True
    assert (out / "d.bin").read_bytes() == src.read_bytes()

    # A colliding destination is rejected before any transfer starts.
    (out / "d.bin").write_bytes(b"other")
    clash = client.download("root1", out)
    assert clash and clash[0]["ok"] is False
    assert clash[0]["error"]["code"] == "COLLISION"

    # Resumable segmented downloads persist their segment bitmap.
    seg_client = DirectUnpackClient()
    seg_client.retries = 0
    payload = tmp_path / "seg.bin"
    payload.write_bytes(os.urandom(300_000))
    seg_client.upload(payload, folder_id="root1")
    seg_out = tmp_path / "seg_out"
    seg = seg_client.download("root1", seg_out, segments=2, resume_segments=True)
    assert seg and seg[0]["ok"] is True
    assert (seg_out / "seg.bin").read_bytes() == payload.read_bytes()

    # Two remote files whose names only differ in case collide during planning.
    case_client = DirectUnpackClient()
    case_client.retries = 0
    upper = tmp_path / "Upper.bin"
    upper.write_bytes(b"upper")
    lower = tmp_path / "upper.bin"
    lower.write_bytes(b"lower")
    case_client.upload(upper, folder_id="root1")
    case_client.upload(lower, folder_id="root1")
    with pytest.raises(GofileError, match="collide"):
        case_client.download("root1", tmp_path / "case_out")
