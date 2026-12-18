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


def test_bidirectional_sync_aggregates_push_and_pull_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each direction alone fits the cap; together they must not pass.

    The push side is checked at dispatch against the full limit; the pull side
    must then be checked against what remains, not the limit again.
    """
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 100\n")
    local = tmp_path / "local"
    local.mkdir()
    (local / "local.bin").write_bytes(b"L" * 60)

    from tests.support.repo_client import InMemoryGofileRepoClient

    client = InMemoryGofileRepoClient()
    client.folders["FLD1"] = {
        "id": "FLD1",
        "name": "remote",
        "type": "folder",
        "children": {
            "r1": {
                "id": "r1",
                "name": "remote.bin",
                "type": "file",
                "size": 60,
                "md5": "x",
                "canAccess": True,
            }
        },
    }
    client.files_by_id["r1"] = {"name": "remote.bin", "size": 60, "md5": "x"}

    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.sync import sync_bidirectional

    # A dry run only reports the plan: no budget arithmetic, no cap.
    dry = sync_bidirectional(client, local, "FLD1", dry_run=True)
    assert dry["dry_run"] is True

    with pytest.raises(GofileError) as excinfo:
        sync_bidirectional(client, local, "FLD1")
    # 60 push + 60 pull > 100: the pull side trips on the remaining 40.
    assert excinfo.value.code == "POLICY_DENIED"


def test_sync_pull_dispatch_forwards_the_policy_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_service
) -> None:
    """`sync --pull` must pass the policy through (not silently drop it)."""
    import gofile_tool.transfers.sync as sync_mod
    from gofile_tool.cli.engine import run as engine_run

    seen: dict[str, object] = {}

    def _fake_pull(client, remote, local, **kw):
        seen.update(kw)
        return {"direction": "pull", "dry_run": bool(kw.get("dry_run"))}

    monkeypatch.setattr(sync_mod, "sync_pull", _fake_pull)
    policy_path = tmp_path / "custom.policy.toml"
    policy_path.write_text("", encoding="utf-8")
    envelope, code, _ = engine_run(
        [
            "sync",
            str(tmp_path / "pull-out"),
            "--pull",
            "--folder-id",
            "FLD1",
            "--policy",
            str(policy_path),
            "--json",
        ]
    )
    assert code == 0, envelope
    assert seen.get("policy") == str(policy_path)
