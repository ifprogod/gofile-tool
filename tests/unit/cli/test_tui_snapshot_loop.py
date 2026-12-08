"""TUI snapshot rendering and the interactive loop branches."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli.tui import render_tui_snapshot, run_interactive_tui


def test_tui_snapshot_and_interactive_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.cli import tui

    class Client:
        token = "t"

        def manage(self, action: str) -> dict[str, Any]:
            return {"data": {"rootFolder": "rootid"}}

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            return {
                "data": {
                    "name": "root",
                    "children": [
                        {"id": "d1", "name": "folder", "type": "folder", "size": 0},
                        {"id": "f1", "name": "file", "type": "file", "size": 2048},
                    ],
                }
            }

    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda client: {"storage_bytes": 1})
    snap = tui.collect_tui_snapshot(Client(), local_dir=tmp_path)
    assert snap["remote_target"] == "rootid"
    assert snap["remote_entries"][0]["name"] == "folder/"
    assert snap["remote_entries"][1]["name"] == "file"
    assert "Storage" in render_tui_snapshot(snap)

    class FailingQuota(Client):
        def manage(self, action: str) -> dict[str, Any]:
            raise RuntimeError("quota unavailable")

    monkeypatch.setattr(
        "gofile_tool.api.quota.compute_quota", lambda client: (_ for _ in ()).throw(RuntimeError())
    )
    failed = tui.collect_tui_snapshot(FailingQuota(), local_dir=tmp_path / "missing")
    assert failed["quota"] is None
    assert failed["remote_entries"] == []

    snapshots = [
        {
            "local_root": ".",
            "local_entries": [],
            "remote_target": "rootid",
            "remote_name": "root",
            "remote_entries": [{"id": "d1", "name": "folder/", "type": "folder", "size": 0}],
            "quota": None,
        }
    ]
    monkeypatch.setattr(tui, "collect_tui_snapshot", lambda *a, **k: snapshots[0])
    monkeypatch.setattr(tui, "render_tui_snapshot", lambda *a, **k: "frame")
    answers = iter(["ls child", "back", "ls ", "cd folder", "unknown", "q"])
    result = run_interactive_tui(
        object(),
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["ok"] is True and result["steps"] == 6
    assert result["final_target"] == "d1"

    def eof(prompt: str) -> str:
        raise EOFError

    assert run_interactive_tui(object(), input_fn=eof, output_fn=lambda text: None)["steps"] == 1


def test_tui_remaining_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from gofile_tool.cli import tui

    assert tui._human_bytes(5 * 1024**4) == "5.0 TiB"

    class NoToken:
        token = None

    snap = tui.collect_tui_snapshot(NoToken(), local_dir=tmp_path)
    assert snap["quota"] is None

    class NoRoot:
        token = "t"

        def manage(self, action: str) -> dict[str, Any]:
            return {"data": {"rootFolder": None}}

    monkeypatch.setattr("gofile_tool.api.quota.compute_quota", lambda client: {})
    assert tui.collect_tui_snapshot(NoRoot(), local_dir=tmp_path)["remote_target"] is None
    assert "Storage" not in render_tui_snapshot(
        {
            "local_root": ".",
            "local_entries": [],
            "remote_target": None,
            "remote_name": "",
            "remote_entries": [],
            "quota": None,
        }
    )

    base_snapshot = {
        "local_root": ".",
        "local_entries": [],
        "remote_target": "root",
        "remote_name": "root",
        "remote_entries": [
            {"id": "f1", "name": "file", "type": "file", "size": 1},
            {"id": "d1", "name": "folder/", "type": "folder", "size": 0},
        ],
        "quota": None,
    }
    monkeypatch.setattr(tui, "collect_tui_snapshot", lambda *a, **k: base_snapshot)
    monkeypatch.setattr(tui, "render_tui_snapshot", lambda *a, **k: "frame")
    answers = iter(["back", "ls one", "ls two", "back", "cd missing", "cd folder", "q"])
    result = run_interactive_tui(
        object(),
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["steps"] == 7

    answers = iter(["cd folder", "q"])
    result = run_interactive_tui(
        object(),
        remote_target=None,
        input_fn=lambda prompt: next(answers),
        output_fn=lambda text: None,
    )
    assert result["final_target"] == "d1"
