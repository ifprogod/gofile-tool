"""TUI panes: local links, vanished entries, malformed remote children, loop errors."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.cli import tui
from gofile_tool.errors import GofileError


class _NoToken:
    token = None


class _Remote:
    token = "t"

    def __init__(self, data: Any) -> None:
        self.data = data
        self.warnings: list[str] = []

    def manage(self, action: str) -> dict[str, Any]:
        return {"data": {"rootFolder": "rootid", "statsCurrent": {"storage": 5}, "ipTraffic": {}}}

    def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {"data": self.data, "metadata": {"hasNextPage": False}}


def test_tui_rejects_invalid_max_items(tmp_path: Path) -> None:
    for bad in (0, -1, True, 1.5, "5"):
        with pytest.raises(GofileError) as caught:
            tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path, max_items=bad)
        assert caught.value.code == "INVALID_INPUT"


def test_tui_local_pane_lists_links_without_following_them(tmp_path: Path) -> None:
    (tmp_path / "dir").mkdir()
    (tmp_path / "file.txt").write_bytes(b"0123456789")
    (tmp_path / "link-to-file").symlink_to(tmp_path / "file.txt")
    (tmp_path / "link-to-dir").symlink_to(tmp_path / "dir", target_is_directory=True)
    (tmp_path / "dangling").symlink_to(tmp_path / "missing")
    os.mkfifo(tmp_path / "fifo")

    snap = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path)
    assert snap["local_entries"] == [
        {"name": "dir/", "type": "dir", "size": 0},
        {"name": "dangling", "type": "file", "size": 0},
        {"name": "fifo", "type": "file", "size": 0},
        {"name": "file.txt", "type": "file", "size": 10},
        {"name": "link-to-dir", "type": "file", "size": 0},
        {"name": "link-to-file", "type": "file", "size": 0},
    ]
    limited = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path, max_items=1)
    assert [entry["name"] for entry in limited["local_entries"]] == ["dir/"]
    missing = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path / "missing")
    assert missing["local_entries"] == [] and missing["quota"] is None


def test_tui_local_pane_skips_vanished_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_bytes(b"a")
    (tmp_path / "b.txt").write_bytes(b"bb")
    real_lstat = Path.lstat

    def flaky(self: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        if self.name == "b.txt":
            raise FileNotFoundError(2, "vanished", str(self))
        return real_lstat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", flaky)
    snap = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path)
    assert [entry["name"] for entry in snap["local_entries"]] == ["a.txt"]


def test_tui_remote_pane_tolerates_malformed_children(tmp_path: Path) -> None:
    text = _Remote({"name": "root", "children": "not-a-mapping"})
    snap = tui.collect_tui_snapshot(text, local_dir=tmp_path, remote_target="root")
    assert snap["remote_entries"] == [] and snap["remote_name"] == "root"
    assert snap["quota"]["storage_bytes"] == 5
    assert snap["quota"]["ip_traffic_30d_bytes"] == 0

    mixed = _Remote(
        {
            "name": "root",
            "children": [
                "junk",
                {"id": "f1", "name": "a.bin", "type": "file", "size": "12"},
                {"id": "f2", "name": "b.bin", "type": "file", "size": True},
                {"id": "d1", "name": "sub", "type": "folder", "size": -3},
            ],
        }
    )
    snap = tui.collect_tui_snapshot(mixed, local_dir=tmp_path, remote_target="root")
    assert [(e["name"], e["type"], e["size"]) for e in snap["remote_entries"]] == [
        ("a.bin", "file", 0),
        ("b.bin", "file", 0),
        ("sub/", "folder", 0),
    ]

    mapping = _Remote({"children": {"k": {"id": "f3", "name": "c.bin", "type": "file", "size": 7}}})
    snap = tui.collect_tui_snapshot(mapping, local_dir=tmp_path, remote_target="root")
    assert snap["remote_name"] == "root"
    assert [entry["size"] for entry in snap["remote_entries"]] == [7]

    scalar = _Remote("not-an-object")
    snap = tui.collect_tui_snapshot(scalar, local_dir=tmp_path, remote_target="root")
    assert snap["remote_entries"] == [] and snap["remote_name"] == "root"


def test_tui_loop_survives_snapshot_and_command_errors(tmp_path: Path) -> None:
    class Flaky:
        token = None

        def __init__(self) -> None:
            self.calls = 0

        def info(self, code: str, **kwargs: Any) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                raise GofileError("ACCESS_DENIED", "folder is private")
            if self.calls == 2:
                raise OSError("connection reset")
            return {"data": {"name": "root", "children": {}}}

    outputs: list[str] = []
    answers = iter(["ls ../escape", "ls ok", "q"])
    result = tui.run_interactive_tui(
        Flaky(),
        local_dir=tmp_path,
        remote_target="root",
        input_fn=lambda prompt: next(answers),
        output_fn=outputs.append,
    )
    assert result == {"ok": True, "steps": 3, "final_target": "ok"}
    assert outputs[0] == "gft-tui: folder is private"
    assert outputs[1] == "gft-tui: Invalid content code"
    assert outputs[2] == "gft-tui: connection reset"
    assert "Local" in outputs[3] and "Remote" in outputs[3]


def _throughput_snapshot(**overrides: Any) -> dict[str, Any]:
    snap: dict[str, Any] = {
        "ok": True,
        "local_root": "/tmp",
        "local_entries": [],
        "remote_target": None,
        "remote_name": "",
        "remote_entries": [],
        "quota": None,
        "activity": {"points": [], "ewma_bps": 0.0, "retries": 0, "events": 0},
        "active": None,
    }
    snap.update(overrides)
    return snap


def test_throughput_panel_renders_sparkline_eta_and_retries() -> None:
    from gofile_tool import telemetry

    snap = _throughput_snapshot(
        activity={
            "points": [0, 0, 100, 400, 900, 1600, 2500, 2500, 3600, 4900],
            "ewma_bps": 2048.0,
            "retries": 3,
            "events": 5,
        },
        active={"op": "download", "total": 10_000, "done": 4_000, "t": 0.0},
    )
    out = tui.render_tui_snapshot(snap, no_color=True)
    assert "Throughput" in out
    assert any(ch in telemetry.SPARK_BLOCKS for ch in out)
    assert "2.0 KiB/s" in out
    assert "ETA 2s" in out
    assert "segment retries 3" in out


def test_throughput_panel_stays_hidden_without_activity() -> None:
    out = tui.render_tui_snapshot(_throughput_snapshot(), no_color=True)
    assert "Throughput" not in out


def test_collect_tui_snapshot_carries_activity_fields(tmp_path: Path) -> None:
    snap = tui.collect_tui_snapshot(_NoToken(), local_dir=tmp_path)
    assert isinstance(snap["activity"], dict)
    assert snap["activity"]["points"] == [0] * 10
    assert snap["active"] is None


def test_format_eta_covers_minute_and_hour_scales() -> None:
    assert tui._format_eta(47.9) == "47s"
    assert tui._format_eta(200) == "3m20s"
    assert tui._format_eta(7500) == "2h05m"
    assert tui._format_eta(-3) == "0s"


def test_throughput_line_skips_eta_until_the_first_bytes_land() -> None:
    snap = _throughput_snapshot(
        activity={"points": [0] * 9 + [512], "ewma_bps": 512.0, "retries": 0, "events": 1},
        active={"op": "download", "total": 10_000, "done": 0, "t": 0.0},
    )
    line = tui._throughput_line(snap)
    assert "512 B/s" in line
    assert "ETA" not in line  # nothing completed yet: no honest ETA to show
