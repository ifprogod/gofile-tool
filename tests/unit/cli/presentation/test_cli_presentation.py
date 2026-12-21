"""Terminal presentation is bounded, literal and independent from JSON output."""

import json
import os
import subprocess
import sys

import pytest

from gofile_tool.cli.output import MAX_DISPLAY_FILES, emit, format_size
from gofile_tool.cli.parser import ALIASES, COMMANDS, EXTENDED_COMMANDS, build_parser


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "—"),
        (True, "—"),
        (-1, "—"),
        (1.5, "—"),
        ("2048", "—"),
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KiB"),
        (1536, "1.5 KiB"),
        (1024**2, "1.0 MiB"),
        (1024**3, "1.0 GiB"),
        (1024**4, "1.0 TiB"),
        (1024**5, "1.0 PiB"),
    ],
)
def test_size_format_is_binary_and_never_invents_missing_values(value, expected):
    assert format_size(value) == expected


def envelope(files):
    return {
        "schema_version": "1",
        "ok": True,
        "command": "download",
        "error": None,
        "warnings": [],
        "data": {"files": files},
    }


def test_rich_caps_rows_but_json_keeps_all_results(capsys):
    files = [{"file": f"item-{n:04d}", "size": 1536, "ok": True} for n in range(60)]
    data = envelope(files)
    emit(data, "rich", no_color=True)
    text = capsys.readouterr().out
    assert "1.5 KiB" in text
    assert f"60 file(s) · showing {MAX_DISPLAY_FILES}" in text
    assert "Use --json" in text
    assert "item-0059" not in text
    assert "\x1b[" not in text
    emit(data, "json")
    assert json.loads(capsys.readouterr().out) == data
    assert len(data["data"]["files"]) == 60


def test_rich_empty_and_failed_file_are_explicit(capsys):
    emit(envelope([]), "rich", no_color=True)
    assert "0 file(s)" in capsys.readouterr().out
    emit(envelope([{"file": "bad.bin", "ok": False, "size": None}]), "rich", no_color=True)
    assert "failed" in capsys.readouterr().out


def test_help_is_grouped_complete_and_has_compact_usage():
    text = build_parser().format_help()
    assert text.startswith("usage: gft COMMAND [TARGET] [OPTIONS]")
    for group in ("Transfer", "Inspect", "Account", "Manage", "Links", "Local", "Legacy"):
        assert group in text
    for name in set(COMMANDS + EXTENDED_COMMANDS + list(ALIASES)):
        assert name in text
    assert "gft help COMMAND" in text
    for section in (
        "upload and sync jobs",
        "archive and pack",
        "crypto",
        "repo and backup",
        "serve and controlplane",
        "automation (lifecycle, watch, git-lfs, tui)",
    ):
        assert section in text
    assert "-v, -V, --version" in text


@pytest.mark.parametrize("flag", ["--help", "--version", "-v"])
def test_help_version_do_not_load_network_browser_or_render_stack(flag):
    code = (
        "import sys; from gofile_tool.cli import entrypoint; "
        f"sys.argv=['gft', {flag!r}]; "
        "\ntry: entrypoint()\nexcept SystemExit as error: assert error.code == 0\n"
        "assert not any(name in sys.modules for name in ('requests', 'playwright', 'mcp', 'rich'))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], env=os.environ.copy(), capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_help_tty_styling_and_no_color_paths(monkeypatch):
    import io

    from gofile_tool.cli.output import write_help

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    text = "usage: gft COMMAND\n\nCOMMANDS\n  Transfer download\noptions:\n  --json\n"
    monkeypatch.delenv("NO_COLOR", raising=False)
    stream = Terminal()
    write_help(text, stream)
    assert "\x1b[" in stream.getvalue()
    assert "Transfer download" in stream.getvalue()
    for no_color, environment in [(True, False), (False, True)]:
        stream = Terminal()
        if environment:
            monkeypatch.setenv("NO_COLOR", "1")
        write_help(text, stream, no_color=no_color)
        assert stream.getvalue() == text
    plain = io.StringIO()
    write_help(text, plain)
    assert plain.getvalue() == text
    parser = build_parser()
    destination = io.StringIO()
    parser.print_help(destination)
    assert destination.getvalue() == parser.format_help()
