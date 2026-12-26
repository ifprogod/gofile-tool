"""Friendly parser errors: the missing-COMMAND next step and `-tui` command suggestions."""

import io
import sys

import pytest

from gofile_tool import GofileError
from gofile_tool.cli.command_help import overview_text, show_overview_if_bare
from gofile_tool.cli.parser import build_parser
from gofile_tool.cli.supervisor.entry import entrypoint


class _Terminal(io.StringIO):
    """Minimal stdout stand-in that reports itself as a terminal."""

    def isatty(self) -> bool:
        return True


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


def test_overview_keeps_the_command_groups_and_drops_the_flag_dump() -> None:
    text = overview_text()
    assert text.startswith("usage: gft COMMAND [TARGET] [OPTIONS]")
    assert "Transfer" in text and "Local" in text
    assert "NEXT STEPS" in text and "gft help COMMAND" in text
    assert "QUICK START" in text
    assert "--max-rps" not in text


def test_overview_survives_help_without_the_quick_start_footer(monkeypatch) -> None:
    import gofile_tool.cli.parser as parser_module

    class _Bare:
        def format_help(self) -> str:
            return (
                "usage: gft COMMAND [TARGET] [OPTIONS]\n\nCOMMANDS\n  Transfer  download\n\n"
                "positional arguments:\n  COMMAND  operation\n\noptions:\n  -h  help\n"
            )

    monkeypatch.setattr(parser_module, "build_parser", lambda: _Bare())
    text = overview_text()
    assert text.startswith("usage: gft COMMAND")
    assert "NEXT STEPS" in text
    assert "QUICK START" not in text
    assert "positional arguments" not in text


def test_bare_gft_on_a_terminal_prints_the_overview(monkeypatch) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stdout", terminal)
    assert show_overview_if_bare([]) == 0
    assert "NEXT STEPS" in terminal.getvalue()


def test_overview_is_skipped_for_other_calls_and_pipes(monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdout", _Terminal())
    assert show_overview_if_bare(["info", "CODE"]) is None
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert show_overview_if_bare([]) is None


def test_bare_gft_entrypoint_exits_zero_on_a_terminal(monkeypatch) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "argv", ["gft"])
    monkeypatch.setattr(sys, "stdout", terminal)
    with pytest.raises(SystemExit) as exit_info:
        entrypoint()
    assert exit_info.value.code == 0
    assert "NEXT STEPS" in terminal.getvalue()


def test_missing_target_hint_names_the_command_form() -> None:
    from gofile_tool.cli.engine import run

    envelope, code, _ = run(["info", "--json"])
    assert code == 2
    assert envelope["error"]["message"] == "A target is required"
    assert "gft info TARGET" in envelope["error"]["suggestion"]
