"""Fixed next-step hints: envelope field, lookup rules, and human-mode rendering."""

from __future__ import annotations

import json

from gofile_tool.cli.output import _emit_plain, emit
from gofile_tool.errors import GofileError
from gofile_tool.suggestions import SUGGESTIONS, suggestion_for


def test_suggestion_for_known_code():
    hint = suggestion_for("WEBSITE_TOKEN_UNAVAILABLE")
    assert hint is not None
    assert "quickjs" in hint


def test_suggestion_for_unknown_or_missing_code():
    assert suggestion_for("NOT_A_REAL_CODE") is None
    assert suggestion_for(None) is None
    assert suggestion_for("") is None


def test_every_hint_is_nonempty_text():
    assert SUGGESTIONS  # the table must not be empty
    for code, hint in SUGGESTIONS.items():
        assert isinstance(code, str) and code.isupper(), code
        assert isinstance(hint, str) and hint.strip(), code


def test_error_envelope_carries_suggestion_field():
    data = GofileError("AUTH_REQUIRED", "no token").as_dict()
    assert data["suggestion"] is not None
    assert "GOFILE_TOKEN" in data["suggestion"]


def test_error_specific_suggestion_overrides_the_code_hint():
    data = GofileError("INVALID_INPUT", "m", suggestion="Add -U/--unlimited.").as_dict()
    assert data["suggestion"] == "Add -U/--unlimited."


def test_error_without_an_override_keeps_the_code_hint():
    data = GofileError("INVALID_INPUT", "m").as_dict()
    assert data["suggestion"] == suggestion_for("INVALID_INPUT")


def test_error_envelope_suggestion_is_null_for_unmapped_code():
    data = GofileError("MADE_UP_CODE", "mystery").as_dict()
    assert data["suggestion"] is None


def test_plain_mode_prints_hint(capsys):
    envelope = {
        "schema_version": "1",
        "ok": False,
        "command": "upload",
        "data": None,
        "error": GofileError("RATE_LIMIT", "slow down").as_dict(),
        "warnings": [],
    }
    _emit_plain(envelope)
    out = capsys.readouterr().out
    assert "RATE_LIMIT: slow down" in out
    assert "hint: Back off and retry" in out


def test_plain_mode_omits_hint_when_absent(capsys):
    envelope = {
        "schema_version": "1",
        "ok": False,
        "command": "upload",
        "data": None,
        "error": {"code": "X", "message": "m", "suggestion": None},
        "warnings": [],
    }
    _emit_plain(envelope)
    out = capsys.readouterr().out
    assert "hint:" not in out


def test_rich_mode_prints_hint(capsys):
    envelope = {
        "schema_version": "1",
        "ok": False,
        "command": "upload",
        "data": None,
        "error": GofileError("DEADLINE", "too slow").as_dict(),
        "warnings": [],
    }
    emit(envelope, "rich", no_color=True, width=100)
    out = capsys.readouterr().out
    assert "hint:" in out
    assert "Raise --deadline" in out


def test_json_mode_is_machine_shaped_with_suggestion(capsys):
    envelope = {
        "schema_version": "1",
        "ok": False,
        "command": "upload",
        "data": None,
        "error": GofileError("NOT_FOUND", "missing").as_dict(),
        "warnings": [],
    }
    emit(envelope, "json")
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["error"]["suggestion"] == suggestion_for("NOT_FOUND")
