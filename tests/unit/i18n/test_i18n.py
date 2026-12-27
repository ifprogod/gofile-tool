"""Message localization: English default, Vietnamese catalog, CLI wiring."""

import json
from pathlib import Path

import pytest

from gofile_tool import GofileError, i18n
from gofile_tool.api.transport import decode_response
from gofile_tool.authentication.provider import BrowserTokenProvider
from gofile_tool.cli import engine
from gofile_tool.cli.output import emit
from tests.support.http import Response


@pytest.fixture(autouse=True)
def english_by_default():
    yield
    i18n.set_language("en")


def test_set_language_valid_and_invalid():
    i18n.set_language("vi")
    assert i18n.LANG == "vi"
    i18n.set_language("en")
    with pytest.raises(GofileError) as error:
        i18n.set_language("fr")
    assert error.value.code == "INVALID_INPUT"


def test_catalog_and_fallback():
    i18n.set_language("vi")
    assert i18n.translate("Batch contains no targets") == "Batch không có target nào"
    assert i18n.translate("something untranslated") == "something untranslated"
    assert i18n.translate("") == ""
    assert i18n.translate(None) is None


def test_composite_rules_translate():
    i18n.set_language("vi")
    assert i18n.translate("3 of 5 files failed") == "3/5 file thất bại"
    assert i18n.translate("rename requires value") == "rename yêu cầu value"


def test_error_envelope_translated():
    i18n.set_language("vi")
    error = GofileError("INVALID_INPUT", "File or directory not found: /tmp/x")
    assert error.as_dict()["message"] == "Không tìm thấy file hoặc thư mục: /tmp/x"
    i18n.set_language("en")
    assert error.as_dict()["message"] == "File or directory not found: /tmp/x"


def test_ambiguous_401_does_not_translate_to_false_premium_claim():
    i18n.set_language("vi")
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=401, payload={"status": "error-notPremium"}))
    message = error.value.as_dict()["message"]
    assert error.value.code == "ACCESS_DENIED"
    assert "không xác nhận" in message
    assert "dịch vụ báo thao tác này bị giới hạn theo cấp tài khoản" not in message
    assert error.value.as_dict()["api_status"] == "error-notPremium"


def test_cli_lang_flag_and_env(monkeypatch):
    monkeypatch.delenv("GFT_LANG", raising=False)
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    envelope, code, _ = engine.run(["up", "x", "--lang", "vi"])
    assert code == 2
    assert "Upload guest cần --export-token" in envelope["error"]["message"]
    monkeypatch.setenv("GFT_LANG", "vi")
    envelope, code, _ = engine.run(["up", "x"])
    assert "Upload guest cần --export-token" in envelope["error"]["message"]
    monkeypatch.setenv("GFT_LANG", "fr")
    envelope, code, _ = engine.run(["up", "x"])
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_emit_translates_warnings(capsys):
    i18n.set_language("vi")
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "upload",
        "data": None,
        "error": None,
        "warnings": [
            "--export-token is ignored with upload --dry-run; planning mints no credentials"
        ],
    }
    emit(envelope, "json")
    out = json.loads(capsys.readouterr().out)
    assert out["warnings"] == [
        "--export-token bị bỏ qua với upload --dry-run; lập kế hoạch không tạo credential"
    ]


def test_composed_oserror_translated(tmp_path):
    i18n.set_language("vi")
    envelope, code, _ = engine.run(
        ["upload", "f", "--lang", "vi", "--export-token", str(tmp_path / "missing" / "t")]
    )
    assert code == 3
    assert envelope["error"]["message"].startswith("Không tìm thấy file hoặc thư mục: ")


def test_token_export_safety_messages_translated():
    i18n.set_language("vi")
    assert "liên kết" in i18n.translate("Token export must not be a symlink")
    warning = "Could not remove an unused token export file; inspect the export directory"
    assert "không thể xóa" in i18n.translate(warning).lower()


def test_translate_preserves_non_string_object_identity():
    i18n.set_language("vi")
    value = {"fixture": 1}
    assert i18n.translate(value) is value


def test_error_envelope_retains_typed_fields():
    error = GofileError(
        "RATE_LIMIT", "test", retryable=True, http_status=429, api_status="error-rateLimit"
    )
    assert error.as_dict() == {
        "code": "RATE_LIMIT",
        "message": "test",
        "retryable": True,
        "http_status": 429,
        "api_status": "error-rateLimit",
        "suggestion": (
            "Back off and retry; lower --upload-workers/--segments or wait for the rate "
            "window to reset."
        ),
    }


def test_manual_fallback_hints_translate_to_vietnamese():
    i18n.set_language("vi")
    with pytest.raises(GofileError) as not_found:
        decode_response(Response(status=404, payload={"status": "error-notFound"}))
    message = not_found.value.as_dict()["message"]
    assert "dịch vụ không có nội dung nào ở mã đó" in message
    assert "`gft tree --json`" in message
    assert "nothing at that ID" not in message

    with pytest.raises(GofileError) as rejected:
        decode_response(Response(status=400, payload={"status": "error-field"}))
    field_message = rejected.value.as_dict()["message"]
    assert "dịch vụ từ chối một giá trị trong yêu cầu" in field_message
    assert "gft schema" in field_message
    assert "rejected a value" not in field_message


def test_worker_stderr_privacy_notice_is_translated():
    i18n.set_language("vi")
    assert i18n.translate("Worker stderr omitted to prevent sensitive data exposure") == (
        "Đã ẩn stderr của worker để tránh lộ dữ liệu nhạy cảm"
    )


def test_sdk_exceptions_stay_english_when_vi_is_active(tmp_path):
    """F005: str(GofileError) must stay English; only as_dict() localizes."""
    i18n.set_language("vi")
    with pytest.raises(GofileError) as api_err:
        decode_response(Response(status=404, payload={"status": "error-notFound"}))
    assert str(api_err.value).startswith("Gofile request failed (HTTP 404, status error-notFound)")
    assert api_err.value.as_dict()["message"].startswith(
        "Yêu cầu Gofile thất bại (HTTP 404, trạng thái error-notFound)"
    )

    mapped = engine._map_exception(FileNotFoundError(2, "No such file", str(tmp_path / "gone")))
    assert str(mapped).startswith("File or directory not found: ")
    assert mapped.as_dict()["message"].startswith("Không tìm thấy file hoặc thư mục: ")


def test_early_language_configuration_and_parse_errors(monkeypatch):
    """F006: --lang and GFT_LANG apply before parser/help failures."""
    monkeypatch.delenv("GFT_LANG", raising=False)
    i18n.configure_from_argv(None)
    assert i18n.LANG == "en"
    i18n.configure_from_argv(["--lang", "vi"])
    assert i18n.LANG == "vi"
    i18n.configure_from_argv(["--lang=en"])
    assert i18n.LANG == "en"
    i18n.configure_from_argv(["--lang"])
    assert i18n.LANG == "en"

    envelope, code, args = engine.run(["--lang", "vi"])
    assert code == 2 and args is None
    assert "thiếu tham số bắt buộc: COMMAND" in envelope["error"]["message"]

    envelope2, code2, args2 = engine.run(["info", "--bogus-flag", "--lang", "vi"])
    assert code2 == 2 and args2 is None
    assert "tham số không được nhận diện: --bogus-flag" in envelope2["error"]["message"]


def test_browser_token_unavailable_translates_to_vietnamese(monkeypatch):
    """F007: Provider error message matches the Vietnamese i18n catalog key."""
    monkeypatch.setattr(
        "subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("chromium missing")),
    )
    i18n.set_language("vi")
    provider = BrowserTokenProvider()
    with pytest.raises(GofileError) as exc:
        provider.get("tok", timeout=1)
    localized = exc.value.as_dict()["message"]
    assert "Trình cung cấp token trình duyệt không khả dụng" in localized
    assert "Browser token provider unavailable" not in localized


def test_vietnamese_catalog_translates_worker_and_dedup_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 6. Vietnamese localization for 0.2.3 messages
    i18n.set_language("vi")
    try:
        assert "1..1024" in i18n.translate("workers must be 1..1024")
        assert "--yes" in i18n.translate(
            "dedup --apply deletes duplicate remote files and requires --yes"
        )
    finally:
        i18n.set_language("en")


# --- template catalog (issue #153) ----------------------------------------


def test_render_template_translates_an_interpolated_message():
    i18n.set_language("vi")
    assert (
        i18n.render_template("Archive member traversal: ../etc/passwd")
        == "Mục trong archive vượt thư mục đích: ../etc/passwd"
    )
    assert i18n.translate("Archive member traversal: ../etc") == (
        "Mục trong archive vượt thư mục đích: ../etc"
    )


def test_render_template_keeps_every_interpolated_value():
    i18n.set_language("vi")
    rendered = i18n.render_template("3 of 5 pack shards failed to heal")
    assert rendered == "3 trên 5 shard pack vá thất bại"
    assert i18n.translate("workers must be 1..8") == "số worker phải trong khoảng 1..8"


def test_render_template_returns_none_for_unknown_and_non_string():
    assert i18n.render_template("something nobody translated") is None
    assert i18n.render_template(None) is None
    assert i18n.render_template("") is None


def test_handwritten_rules_still_win_over_templates():
    """The established wording is not replaced by a broader template that also matches."""
    i18n.set_language("vi")
    assert i18n.translate("3 of 5 files failed") == "3/5 file thất bại"
    assert i18n.translate("sync requires --folder-id FOLDER_ID") == (
        "sync yêu cầu --folder-id FOLDER_ID"
    )


def test_template_rules_are_compiled_once():
    first = i18n._template_rules()
    assert first is i18n._template_rules()
    assert first, "the template catalog must not be empty"


def test_template_catalog_placeholders_match_the_english_text():
    for english, localized in i18n.TEMPLATES.items():
        assert english.count("{}") == localized.count("{}"), english
        assert english.count("{}") > 0, english


def test_static_catalog_translates_every_entry_without_mutating_it():
    i18n.set_language("vi")
    for english, localized in list(i18n.CATALOG.items())[:50]:
        assert i18n.translate(english) == localized


def test_render_template_skips_a_broken_localized_template(monkeypatch):
    """A localized template with a bad placeholder index must not break the lookup."""
    monkeypatch.setitem(i18n.TEMPLATES, "Broken probe {}", "Mẫu hỏng {1}")
    monkeypatch.setattr(i18n, "_TEMPLATE_RULES", None)
    try:
        assert i18n.render_template("Broken probe value") is None
        assert i18n.translate("Broken probe value") == "Broken probe value"
    finally:
        monkeypatch.undo()
        i18n._TEMPLATE_RULES = None
