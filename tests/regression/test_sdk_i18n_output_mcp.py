"""Regression tests for SDK English error invariance, CLI early i18n/NO_COLOR, batch refresh, and MCP version."""

from argparse import Namespace

import pytest

from gofile_tool import GofileError, __version__, i18n
from gofile_tool.api.transport import decode_response
from gofile_tool.authentication.provider import BrowserTokenProvider
from gofile_tool.cli import engine
from gofile_tool.cli.extended_commands import _download_batch
from gofile_tool.cli.output import output_mode
from tests.support.http import Response


@pytest.fixture(autouse=True)
def _reset_language():
    yield
    i18n.set_language("en")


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


def test_output_mode_honors_argv_when_args_is_none(monkeypatch):
    """F006c: Early errors before parse_args succeed still honor --json and --format."""
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert output_mode(None, ["--json"]) == "json"
    assert output_mode(None, ["--format", "plain"]) == "plain"
    assert output_mode(None, ["--format=json"]) == "json"
    assert output_mode(None, ["--format", "unknown"]) == "rich"
    assert output_mode(None, ["--format=unknown"]) == "rich"
    assert output_mode(None, ["--format"]) == "rich"
    assert output_mode(None, None) == "rich"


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


def test_batch_download_forwards_refresh_links(tmp_path):
    """F008: gft batch --refresh-links passes refresh_links through to client.download."""
    list_file = tmp_path / "targets.txt"
    list_file.write_text("AbCdEf\n", encoding="utf-8")
    captured = {}

    class StubClient:
        def walk(self, code, *, password):
            return []

        def download(self, code, outdir, **kwargs):
            captured["code"] = code
            captured["outdir"] = outdir
            captured.update(kwargs)
            return [{"file": "x.bin", "ok": True}]

        def manage(self, *a, **kw):
            return {}

    args = Namespace(
        target=str(list_file),
        out=str(tmp_path / "dl"),
        workers=2,
        no_verify=False,
        dry_run=False,
        refresh_links=True,
        include=None,
        exclude=None,
        min_size=0,
        max_size=None,
        max_files=100,
    )
    res = _download_batch(StubClient(), args, password=None)
    assert res["failed"] == 0
    assert captured["refresh_links"] is True


def test_mcp_server_exposes_package_version_and_accurate_owner_message(tmp_path):
    """F013: MCP server reports package __version__ and owner-scoped error is accurate."""
    pytest.importorskip("mcp")
    from gofile_tool.integrations.mcp.server import create_server

    srv = create_server(tmp_path)
    lowlevel = getattr(srv, "_mcp_server", srv)
    assert getattr(lowlevel, "version", None) == __version__

    i18n.set_language("vi")
    envelope, code, _ = engine.run(["account", "--lang", "vi"])
    assert code == 3
    assert "yêu cầu quyền chủ sở hữu" in envelope["error"]["message"]
