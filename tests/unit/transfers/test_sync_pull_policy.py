"""sync pull enforces the download byte cap against the exact bytes fetched."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers.sync.pull import sync_pull


def _write_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    config = tmp_path / "xdg" / "gofile-tool"
    config.mkdir(parents=True, exist_ok=True)
    (config / "gft.policy.toml").write_text(body, encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("GFT_POLICY_BYPASS", raising=False)


def _client(size: int) -> SimpleNamespace:
    return SimpleNamespace(
        deadline=30.0,
        walk=lambda code, password=None, _end=None: [
            {"id": "1", "name": "big.bin", "size": size, "md5": "abc", "_parts": []}
        ],
        _get_one=lambda f, out_root, verify, segments=1, _end=None: {"ok": True},
    )


def test_sync_pull_rejects_fetches_over_the_byte_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 10\n")
    with pytest.raises(GofileError) as excinfo:
        sync_pull(_client(1000), "code", tmp_path / "out")
    assert excinfo.value.code == "POLICY_DENIED"


def test_sync_pull_dry_run_and_bypass_skip_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 10\n")
    # A dry run only reports the plan; the cap applies to real transfers.
    plan = sync_pull(_client(1000), "code", tmp_path / "out-dry", dry_run=True)
    assert plan["to_download"] == 1
    # The documented bypass env var still wins.
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")
    result = sync_pull(_client(1000), "code", tmp_path / "out-bypass")
    assert result["downloaded"] == 1
