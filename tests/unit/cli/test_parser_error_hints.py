"""Friendly parser errors: the missing-COMMAND next step and `-tui` command suggestions."""

import pytest

from gofile_tool import GofileError
from gofile_tool.cli.parser import build_parser


def test_missing_command_names_the_next_step() -> None:
    with pytest.raises(GofileError) as error:
        build_parser().parse_args([])
    message = str(error.value)
    assert "COMMAND is required" in message
    assert "gft -h" in message


def test_tui_cluster_suggests_the_tui_command() -> None:
    with pytest.raises(GofileError) as error:
        build_parser().parse_args(["-tui"])
    message = str(error.value)
    assert "Invalid duration 'ui'" in message
    assert "did you mean `gft tui`" in message


def test_plain_bad_duration_names_the_value_without_a_hint() -> None:
    with pytest.raises(GofileError) as error:
        build_parser().parse_args(["-t", "bogus", "--json", "-xyz"])
    message = str(error.value)
    assert "Invalid duration 'bogus'" in message
    assert "did you mean" not in message


def test_alias_cluster_suggestion_uses_the_canonical_command() -> None:
    with pytest.raises(GofileError) as error:
        build_parser().parse_args(["-t", "bogus", "-enc"])
    assert "did you mean `gft encrypt`" in str(error.value)
