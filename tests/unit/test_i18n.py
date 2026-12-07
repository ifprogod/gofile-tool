"""Message localization: English default, Vietnamese catalog, CLI wiring."""

import json

import pytest

from gofile_tool import GofileError, i18n
from gofile_tool.api.transport import decode_response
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
    assert code == 2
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
    }


def test_worker_stderr_privacy_notice_is_translated():
    i18n.set_language("vi")
    assert i18n.translate("Worker stderr omitted to prevent sensitive data exposure") == (
        "Đã ẩn stderr của worker để tránh lộ dữ liệu nhạy cảm"
    )
