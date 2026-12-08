"""TUI snapshot rendering and the interactive loop."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest


def test_tui_snapshot_render_and_interactive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from gofile_tool.cli import tui

    assert tui._human_bytes(500) == "500 B"
    assert tui._human_bytes(2048) == "2.0 KiB"
    assert tui._human_bytes(5 * 1024 * 1024) == "5.0 MiB"

    class TuiClient:
        token = "tok"

        def manage(self, action: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": "acct1",
                    "tier": "free",
                    "rootFolder": "root1",
                    "statsCurrent": {"storage": 1024, "fileCount": 3, "folderCount": 1},
                    "ipTraffic": {},
                }
            }

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "id": code,
                    "name": "root",
                    "children": {"f1": {"id": "f1", "name": "a.txt", "type": "file", "size": 1024}},
                }
            }

        def walk(self, code: str, **kwargs: Any) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "a.txt", "size": 1024, "_parts": []}]

    snap = tui.collect_tui_snapshot(
        TuiClient(), local_dir=tmp_path, remote_target="root1", password=None
    )
    assert snap["quota"]["account_id"] == "acct1"
    rendered = tui.render_tui_snapshot(snap, no_color=True, width=80)
    assert "Storage: 1.0 KiB" in rendered and "a.txt" in rendered

    res_once = tui.run_interactive_tui(
        TuiClient(),
        local_dir=tmp_path,
        remote_target="root1",
        password=None,
        no_color=True,
        input_fn=lambda _: "q",
        output_fn=lambda _: None,
    )
    assert res_once["ok"] is True
