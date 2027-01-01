"""Contracts for the rendered help pages: one real example per command, and legible spacing.

The bug these tests pin down was reported from a phone: argparse printed option entries
back-to-back and shrank the description column until one option's wrapped text sat directly above
the next option's flag, so the two read as a single sentence. A second, quieter defect was that ten
commands had no example of their own and fell back to ``gft <command> --help``.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from gofile_tool.cli.command_help import bare_next_steps, command_help_text
from gofile_tool.cli.command_help.api import _help_example
from gofile_tool.cli.extended_commands import COMMANDS as EXTENDED_COMMANDS
from gofile_tool.cli.local_state import state_parser
from gofile_tool.cli.parser import COMMANDS, build_parser, help_text_for_argv
from gofile_tool.cli.parser.help_format import GftHelpFormatter, wrap_block
from gofile_tool.cli.vocabulary import FRONTEND_ALIASES, FrontendParser
from gofile_tool.errors import GofileError
from gofile_tool.jobs import temp_downloads
from gofile_tool.jobs.download_queue import queue_parser
from gofile_tool.plugins.cli import plugin_parser

# `register` is named twice by the registries (core list plus `*OPERATIONS`); the help surface is
# one page per distinct command, so the audit runs on the deduplicated list. The front-end
# commands (`check`, `queue`, `profile`, `skill`, `plugin`, `mcp`, `commands`, `examples`,
# `state`) own their parsers and are audited too, without their aliases.
FRONTEND_COMMANDS = ["check", "profile", "queue", "skill", "plugin", "mcp", "commands", "examples"]
FRONTEND_COMMANDS += ["state"]
ALL_COMMANDS = list(dict.fromkeys([*COMMANDS, *EXTENDED_COMMANDS, *FRONTEND_COMMANDS]))
EXAMPLE_LINE = re.compile(r"^Example: (.+)$", re.MULTILINE)


def _examples_from_help(command: str) -> list[str]:
    """Return the copy-pasteable example lines a command's help page documents."""
    return EXAMPLE_LINE.findall(command_help_text(command))


ROOT = Path(__file__).resolve().parents[3]


def _render(command: str, columns: int) -> str:
    """Render one command's help for a fixed terminal width."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("COLUMNS", str(columns))
        return command_help_text(command)


@pytest.fixture(scope="module")
def cli_grammar():
    """Return the docs gate's CLI grammar checker, so examples are validated by the same rule."""
    path = ROOT / "tools" / "quality" / "doc_rules.py"
    spec = importlib.util.spec_from_file_location("_gft_doc_rules", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_every_command_help_documents_its_own_example() -> None:
    # `_help_example` describes the registry commands; a front-end command documents its example
    # in its own parser epilog, which the help page carries verbatim.
    fallback = [
        command
        for command in ALL_COMMANDS
        if command not in FRONTEND_COMMANDS and _help_example(command) == f"gft {command} --help"
    ]
    assert fallback == [], f"commands without a real example: {fallback}"
    # 77 distinct registry commands (`register` is listed twice) plus 9 front-end commands.
    assert len(ALL_COMMANDS) == 86
    assert (
        not set(FRONTEND_ALIASES)
        - set(FRONTEND_COMMANDS)
        - {"profiles", "config", "pf", "ck", "q", "sk"}
    )
    missing = []
    for command in ALL_COMMANDS:
        if not _examples_from_help(command):
            missing.append(command)
        # `gft help mcp` renders the `gft-mcp` launcher, whose prog is the entry-point name.
        if command != "mcp" and not command_help_text(command).startswith(f"usage: gft {command}"):
            missing.append(f"{command} (usage line)")
    assert missing == [], f"help pages without an Example line: {missing}"
    examples = [
        _help_example(command) for command in ALL_COMMANDS if command not in FRONTEND_COMMANDS
    ]
    assert len(set(examples)) == len(examples), "every command needs a distinct example"


def test_every_example_is_a_parseable_gft_invocation(cli_grammar) -> None:
    # `gft mcp` hands its arguments to the `gft-mcp` launcher parser rather than to the global one,
    # so the repo-wide grammar gate cannot resolve `--read-root`; that page is covered by the
    # launcher's own tests plus `test_every_parser_family_uses_the_shared_formatter`.
    audited = [command for command in ALL_COMMANDS if command != "mcp"]
    broken: dict[str, list[str]] = {}
    for command in audited:
        for example in _examples_from_help(command):
            issues = cli_grammar._shell(example + "\n", True)
            if issues:
                broken[f"{command}: {example}"] = issues
    assert broken == {}
    mcp_help = command_help_text("mcp")
    assert "Example: gft mcp --read-root ./data" in mcp_help
    assert "--read-root READ_ROOT" in mcp_help


def test_narrow_help_never_runs_entries_together() -> None:
    text = _render("download", 44)
    lines = text.splitlines()
    flag_lines = [index for index, line in enumerate(lines) if re.match(r"^  -{1,2}\w", line)]
    assert flag_lines, text
    for index in flag_lines:
        previous = lines[index - 1]
        separated = previous == "" or previous.endswith(":")
        assert separated, f"entry at line {index} is not separated: {lines[index]!r}"
    # With the invocation on its own line, no entry may keep the two-column shape.
    assert not any(re.match(r"^  -{1,2}[\w, -]+\s{2,}\S", line) for line in lines)


def test_wide_help_keeps_the_two_column_layout() -> None:
    text = _render("download", 100)
    # Python 3.13 renders the invocation as `-o, --out OUT`; 3.11 and 3.12 render
    # `-o OUT, --out OUT`. Both keep the description on the same line at a wide terminal.
    assert re.search(r"^  -o\b.*--out.*\s{2,}output directory or file$", text, re.MULTILINE), text


def test_narrow_help_wraps_prose_without_wrapping_the_example() -> None:
    text = _render("upload", 44)
    # The credential note is a single long prose line; it is wrapped instead of running off screen.
    note = next(line for line in text.splitlines() if line.startswith("Credentials:"))
    assert len(note) <= 44
    assert note.endswith("--token-file")
    # The example is a command to paste, so it stays on one line even past the terminal width.
    assert "\nExample: gft upload ./document.pdf --export-token ./guest.token" in text


def test_every_parser_family_uses_the_shared_formatter() -> None:
    parsers = [
        build_parser(),
        queue_parser(),
        state_parser(),
        plugin_parser(),
        temp_downloads._parser(),
        FrontendParser(prog="gft check"),
    ]
    for parser in parsers:
        assert isinstance(parser._get_formatter(), GftHelpFormatter), parser.prog


def test_hand_laid_blocks_keep_their_line_structure(monkeypatch: pytest.MonkeyPatch) -> None:
    # The command groups and the quick start are authored as columns; argparse must not reflow
    # them into a paragraph (which is what a plain HelpFormatter does).
    for columns in ("44", "100"):
        monkeypatch.setenv("COLUMNS", columns)
        text = build_parser().format_help()
        assert "\n  Transfer    download (dl, d)" in text
        assert "\nQUICK START\n" in text
        assert "\nExecutables: gft, gofile-tool, gf" in text


def test_overview_footer_stacks_on_a_narrow_terminal() -> None:
    narrow = bare_next_steps(44).splitlines()
    assert narrow[0] == "  gft -h"
    assert all(len(line) <= 44 for line in narrow)
    assert narrow[1].startswith("    every option")
    wide = bare_next_steps(100).splitlines()
    assert wide[0] == "  gft -h              every option, grouped by task"
    assert len(wide) == 4


def test_formatter_accepts_an_explicit_width() -> None:
    formatter = GftHelpFormatter("gft", width=44)
    assert formatter._width == 44
    # A supplied width skips the terminal lookup and still caps the description column.
    assert formatter._max_help_position == 8


def test_wrap_block_reads_the_terminal_when_no_width_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COLUMNS", "40")
    wrapped = wrap_block("x " * 30)
    assert max(len(line) for line in wrapped.splitlines()) <= 40


def test_a_group_heading_names_its_members_instead_of_failing_bare() -> None:
    # `gft -h` advertises `Transfer`, `Manage`, `Crypto`, ... as headings, so `gft help transfer`
    # has to answer with the group rather than "unknown command".
    with pytest.raises(GofileError) as error:
        command_help_text("transfer")
    assert error.value.code == "INVALID_INPUT"
    message = str(error.value)
    assert "transfer is a command group, not a command" in message
    assert "download" in message and "check" in message
    assert "gft commands --group transfer" in message
    with pytest.raises(GofileError) as unknown:
        command_help_text("not-a-command")
    assert "Unknown command for help" in str(unknown.value)


def test_help_is_recognized_after_a_global_option() -> None:
    # `gft --lang vi help check` used to fail as an unknown COMMAND choice, because `help` was only
    # recognized as the first token.
    assert "usage: gft check" in help_text_for_argv(["--lang", "vi", "help", "check"])
    assert "usage: gft state" in help_text_for_argv(["--json", "help", "state"])
    assert "usage: gft download" in help_text_for_argv(["help", "--lang", "vi", "download"])
    assert "usage: gft check" in help_text_for_argv(["help", "check", "--json"])
    # Both `--option=value` and a boolean flag may sit on either side of `help`.
    assert "usage: gft check" in help_text_for_argv(["--lang=vi", "help", "check"])
    assert "usage: gft check" in help_text_for_argv(["help", "--json", "--lang=vi", "check"])
    assert help_text_for_argv(["--json", "info", "CONTENT_ID"]) is None
    assert "usage: gft COMMAND" in help_text_for_argv(["help", "-h"])
    # An unknown option is not silently dropped: it is reported as a second token.
    with pytest.raises(GofileError):
        help_text_for_argv(["help", "--bogus", "check"])
