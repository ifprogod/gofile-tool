"""CLI guards: dedup --apply needs --yes, clone needs --destination."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool.cli.engine import run as engine_run


def test_cli_dedup_and_clone_require_confirmation_and_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 4. CLI safety gates on dedup --apply (requires --yes) and clone (requires --destination)
    monkeypatch.setenv("GOFILE_TOKEN", "t")
    env_dd, code_dd, _ = engine_run(["dedup", "folderRoot1", "--apply"])
    assert code_dd == 2 and "--yes" in env_dd["error"]["message"]
    env_cl, code_cl, _ = engine_run(["clone", "SHARE99"])
    assert code_cl == 2 and "--destination" in env_cl["error"]["message"]
