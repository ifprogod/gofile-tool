"""A safety flag must never be silently ignored by a mutating command."""

from unittest.mock import Mock

import pytest

from gofile_tool.cli import engine
from gofile_tool.cli.parser import ALIASES, build_parser

COMMANDS = next(action.choices for action in build_parser()._actions if action.dest == "cmd")


@pytest.mark.parametrize(
    "command",
    [
        c
        for c in COMMANDS
        if ALIASES.get(c, c) not in {"upload", "download", "batch", "sync", "pack-heal"}
    ],
)
def test_dry_run_rejected_before_client_or_token_side_effects(monkeypatch, tmp_path, command):
    client = Mock()
    monkeypatch.setattr(engine.runner, "Gofile", client)
    token = tmp_path / "export.token"
    envelope, code, _ = engine.run(
        [command, "target", "--yes", "--dry-run", "--export-token", str(token), "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--dry-run" in envelope["error"]["message"]
    client.assert_not_called()
    assert not token.exists()
