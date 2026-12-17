"""Local `cache` command and `dedup --against-cache` dispatch."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from gofile_tool.cli import commands, output
from gofile_tool.cli.engine import run as engine_run
from gofile_tool.cli.parser import build_parser


def _run(argv: list[str]) -> dict[str, Any]:
    envelope, code, _ = engine_run([*argv, "--json"])
    assert code == 0, envelope
    return cast(dict[str, Any], envelope["data"])


def test_cache_stats_and_purge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    stats = _run(["cache", "--json"])
    assert stats["cache"]["blobs"] == 0
    assert stats["cache"]["max_bytes"] == 5 * (1 << 30)

    from gofile_tool.cache import BlobStore

    src = tmp_path / "x.bin"
    src.write_bytes(b"one blob")
    with BlobStore() as store:
        store.put_file(src, source_id="s1")
    purged = _run(["cache", "purge", "--json"])
    assert purged["purge"]["removed"] == 1


def test_cache_rejects_unknown_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    envelope, code, _ = engine_run(["cache", "shrug", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "stats" in envelope["error"]["message"]


def test_dedup_against_cache_reports_hits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    cached = tmp_path / "cached.bin"
    cached.write_bytes(b"already downloaded")
    fresh = tmp_path / "fresh.bin"
    fresh.write_bytes(b"never seen before")

    from gofile_tool.cache import BlobStore

    with BlobStore() as store:
        store.put_file(cached)

    sep = "," if False else ","  # targets are comma-separated
    result = _run(["dedup", f"{cached}{sep}{fresh}", "--against-cache", "--json"])
    assert result["total"] == 2
    assert result["matched"] == 1
    by_name = {entry["file"]: entry for entry in result["files"]}
    assert by_name[str(cached)]["in_cache"] is True
    assert by_name[str(fresh)]["in_cache"] is False


def test_download_forwards_cache_flags() -> None:
    captured: dict[str, Any] = {}

    class Client:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            captured.update(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(["download", "abc", "--use-cache", "--cache-size", "100MiB"])
    envelope = output.empty_envelope()
    result = commands.execute(Client(), args, None, envelope)  # type: ignore[arg-type]
    assert result["failed"] == 0
    assert captured["use_cache"] is True
    assert captured["cache_size"] == 100 * (1 << 20)


def test_dedup_against_cache_requires_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    envelope, code, _ = engine_run(["dedup", "--against-cache", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "PATH" in envelope["error"]["message"]


def test_dedup_against_cache_rejects_non_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    directory = tmp_path / "adir"
    directory.mkdir()
    envelope, code, _ = engine_run(["dedup", str(directory), "--against-cache", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "regular file" in envelope["error"]["message"]
