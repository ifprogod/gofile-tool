"""Presentation is bounded, literal and independent from automation data."""

import json
import re

import pytest

from gofile_tool.cli import engine
from gofile_tool.cli.catalog import GROUPS, catalog_main
from gofile_tool.cli.command_help import command_help_text
from gofile_tool.cli.output import emit, empty_envelope
from gofile_tool.cli.presentation import add_display_arguments, display_options
from gofile_tool.cli.profiles import dispatch, expand, profile_main
from gofile_tool.errors import GofileError


def test_command_catalog_filters_aliases_examples_and_locality(capsys):
    assert catalog_main("commands", ["--group", "transfer", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert {row["command"] for row in data["commands"]} == set(GROUPS["transfer"])
    assert data["network_access"] is False
    assert catalog_main("examples", ["dl", "--search", "DOWNLOAD", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["data"]["commands"]) == 1
    assert catalog_main("examples", ["--search", "no-match", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["commands"] == []
    with pytest.raises(GofileError):
        catalog_main("examples", ["unrecognized"])
    assert dispatch(["commands", "--json"]) == 0
    capsys.readouterr()
    assert "Offline command discovery" in command_help_text("examples")


@pytest.mark.parametrize("theme", ["cyan", "violet", "ocean", "mono"])
def test_records_are_literal_and_truncated_only_on_screen(theme, capsys):
    envelope = empty_envelope()
    envelope.update(
        ok=True,
        command="check-downloads",
        data={
            "jobs": [
                {
                    "index": i,
                    "target": f"[red]target{i}[/red]",
                    "status": "downloaded",
                    "total_files": 1,
                    "error_codes": [],
                }
                for i in range(4)
            ],
            "failed": 0,
            "admitted_payload_bytes": 12,
            "observed_payload_bytes": 12,
        },
    )
    emit(envelope, "rich", True, theme=theme, width=100, rows=2, compact=True)
    text = capsys.readouterr().out
    assert "[red]target0[/red]" in text
    assert "target3" not in text
    assert "showing 2" in text
    assert "retention renewal" in text
    emit(envelope, "json", theme=theme, rows=1, compact=True)
    assert json.loads(capsys.readouterr().out) == envelope


def test_targets_profiles_and_catalog_tables_and_fallback(capsys):
    for data in (
        {"targets": ["[bold]code[/bold]"], "preview": True},
        {"profiles": ["weekly"]},
        {"commands": [{"command": "check", "group": "transfer", "example": "gft ck links.txt"}]},
        {"arbitrary": "value"},
    ):
        envelope = dict(empty_envelope(), ok=True, data=data)
        emit(envelope, "rich", True, width=100)
        text = capsys.readouterr().out
        assert text.strip()
        if data.get("preview"):
            assert "PREVIEW" in text
            assert "[bold]code[/bold]" in text


@pytest.mark.parametrize(
    "flag,value",
    [
        ("--width", "39"),
        ("--width", "1001"),
        ("--rows", "0"),
        ("--rows", "100001"),
        ("--theme", "unknown"),
    ],
)
def test_invalid_display_values_fail_before_work(flag, value, capsys):
    assert engine.main(["doctor", "--local", flag, value]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_INPUT"


def test_display_options_defaults_and_bounds():
    import argparse

    parser = argparse.ArgumentParser()
    add_display_arguments(parser)
    assert display_options(None) == {"theme": "cyan", "width": None, "rows": 50, "compact": False}
    assert display_options(parser.parse_args(["--width", "1000", "--rows", "100000", "--compact"]))[
        "compact"
    ]


def test_profile_path_resolve_and_presentation(tmp_path, capsys):
    path = tmp_path / "profiles.json"
    base = ["--config", str(path), "--json"]
    assert profile_main(["path", *base]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["exists"] is False
    assert profile_main(["init", *base]) == 0
    capsys.readouterr()
    assert profile_main(["resolve", "weekly", *base]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["execution_consent_saved"] is False
    assert "--jobs=1" in data["options"]
    assert expand(["pf", "path", *base]) == ["pf", "path", *base]
    assert dispatch(["config", "list", *base, "--format", "rich", "--theme", "violet"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_commands_count_flag_filters_and_reports(capsys):
    assert catalog_main("commands", ["--count", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["count"] == sum(len(group) for group in GROUPS.values())
    assert "commands" not in data
    assert catalog_main("commands", ["--group", "transfer", "--count", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["count"] == len(GROUPS["transfer"])
    assert catalog_main("commands", ["--search", "upload", "--count", "--json"]) == 0
    searched = json.loads(capsys.readouterr().out)["data"]["count"]
    assert 0 < searched < data["count"]


def test_frontend_commands_appear_in_invalid_choice_error():
    from gofile_tool.cli.parser import build_parser

    with pytest.raises(GofileError) as error:
        build_parser().parse_args(["definitely-not-a-command"])
    message = str(error.value)
    # argparse renders choices with repr() on CPython 3.11/3.13/3.14 but with
    # str() on 3.12 (Lib/argparse.py _check_value); the contract is that every
    # frontend command is listed as its own token, quoted or not.
    for frontend in ("check", "queue", "skill", "plugin", "commands", "examples", "profile"):
        assert re.search(rf"(?<![A-Za-z0-9_-]){re.escape(frontend)}(?![A-Za-z0-9_-])", message)


def test_reference_is_generated_from_current_parsers():
    from tools.quality.generate_cli_reference import ROOT, render

    assert (ROOT / "docs/reference/cli-options.md").read_text() == render()


def test_disposable_error_envelope_matches_bundled_schema(tmp_path, capsys):
    from importlib.resources import files

    import jsonschema

    from gofile_tool.jobs.temp_downloads import main

    assert main([str(tmp_path / "missing")]) == 6
    envelope = json.loads(capsys.readouterr().out)
    schema = json.loads(files("gofile_tool").joinpath("schema.json").read_text())
    jsonschema.validate(envelope, schema)


def test_reference_is_generated_from_current_parsers_in_every_locale():
    from tools.quality.generate_cli_reference import OUTPUTS, render

    for locale, path in OUTPUTS.items():
        assert path.read_text() == render(locale), locale


def test_vietnamese_reference_covers_every_flag_in_english_order():
    from tools.quality.generate_cli_reference import OUTPUTS

    def blocks(path):
        return [
            line[5:].strip().strip("`")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("#### ")
        ]

    english = blocks(OUTPUTS["en"])
    assert english == blocks(OUTPUTS["vi"])
    # Repeated flag names (--json, --format) appear once per parser section, never lost.
    assert len(english) > len(set(english))


def test_reference_generation_refuses_untranslated_wording(monkeypatch, tmp_path):
    import json

    from tools.quality import generate_cli_reference as gen

    payload = json.loads(gen.TRANSLATIONS.read_text(encoding="utf-8"))
    payload["help"].pop(next(iter(payload["help"])))
    path = tmp_path / "wording.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(gen, "TRANSLATIONS", path)
    try:
        gen.render("vi")
    except SystemExit as exc:
        assert "missing vi wording for help sentence" in str(exc)
    else:  # pragma: no cover - a silent miss would ship English prose
        raise AssertionError("render() accepted an untranslated help sentence")


def test_reference_generation_refuses_malformed_wording(monkeypatch, tmp_path):
    import json

    from tools.quality import generate_cli_reference as gen

    payload = json.loads(gen.TRANSLATIONS.read_text(encoding="utf-8"))
    payload.pop("groups")
    path = tmp_path / "wording.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(gen, "TRANSLATIONS", path)
    try:
        gen.render("vi")
    except SystemExit as exc:
        assert "'groups' table" in str(exc)
    else:  # pragma: no cover - a malformed file must fail loudly
        raise AssertionError("render() accepted a wording file without groups")


def test_reference_generation_rejects_unknown_locale():
    import pytest

    from tools.quality.generate_cli_reference import render

    with pytest.raises(SystemExit, match="unsupported locale 'fr'"):
        render("fr")


def test_reference_main_writes_and_checks_every_locale(monkeypatch, tmp_path):
    from tools.quality import generate_cli_reference as gen

    outputs = {locale: tmp_path / f"cli-options.{locale}.md" for locale in gen.LOCALES}
    monkeypatch.setattr(gen, "OUTPUTS", outputs)
    assert gen.main([]) == 0
    assert all(path.exists() for path in outputs.values())
    assert gen.main(["--check"]) == 0
    assert gen.main(["--check", "--locale", "vi"]) == 0
    outputs["vi"].write_text("stale\n", encoding="utf-8")
    assert gen.main(["--check", "--locale", "vi"]) == 1


def test_reference_generation_ignores_terminal_width(monkeypatch):
    from tools.quality import generate_cli_reference as gen

    baseline = gen.render("en")
    monkeypatch.setenv("COLUMNS", "37")
    assert gen.render("en") == baseline
    monkeypatch.delenv("COLUMNS", raising=False)
    assert gen.render("en") == baseline
