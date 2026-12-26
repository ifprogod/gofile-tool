"""`gft link-info` parses offline; `gft update-check` makes exactly one redirect-free request."""

from __future__ import annotations

import pytest

from gofile_tool import __version__
from gofile_tool.cli import engine, link_and_update
from gofile_tool.errors import GofileError


@pytest.mark.parametrize(
    "value",
    [
        "https://gofile.io/d/AbCdEf12",
        "http://www.gofile.io/d/AbCdEf12",
        "gofile.io/d/AbCdEf12",
        "www.gofile.io/d/AbCdEf12/name.bin",
        "https://gofile.io/?c=AbCdEf12",
    ],
)
def test_share_urls_normalize_to_the_canonical_link(value: str) -> None:
    parsed = link_and_update.parse_link(value)
    assert parsed["kind"] == "url"
    assert parsed["code"] == "AbCdEf12"
    assert parsed["url"] == "https://gofile.io/d/AbCdEf12"
    assert parsed["exists"].startswith("unknown")


def test_bare_code_is_accepted_without_a_url() -> None:
    parsed = link_and_update.parse_link("  AbCdEf12  ")
    assert parsed["kind"] == "code"
    assert parsed["host"] is None
    assert parsed["url"] == "https://gofile.io/d/AbCdEf12"


def test_trailing_segments_are_reported() -> None:
    parsed = link_and_update.parse_link("https://gofile.io/d/AbCdEf12/video.mp4")
    assert parsed["trailing_segments"] is True


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        ("", "requires a share URL"),
        ("ftp://gofile.io/d/AbCdEf12", "Unsupported URL scheme"),
        ("https://example.com/d/AbCdEf12", "Not a Gofile share URL host"),
        ("https://gofile.io/about", "without a content code"),
        ("https://gofile.io/d/no", "not a content code"),
        ("not a code!", "Not a Gofile share URL"),
    ],
)
def test_unusable_inputs_are_named(value: str, fragment: str) -> None:
    with pytest.raises(GofileError) as rejected:
        link_and_update.parse_link(value)
    assert rejected.value.code == "INVALID_INPUT"
    assert fragment in str(rejected.value)


def test_link_info_command_returns_the_parse() -> None:
    envelope, code, _ = engine.run(["link-info", "https://gofile.io/d/AbCdEf12", "--json"])
    assert code == 0
    assert envelope["command"] == "link-info"
    assert envelope["data"]["code"] == "AbCdEf12"


@pytest.mark.parametrize(
    ("current", "latest", "expected"),
    [
        ("0.2.6", "0.2.6", False),
        ("0.2.6", "0.2.7", True),
        ("0.2.6", "0.3.0", True),
        ("0.2.10", "0.2.9", False),
        ("0.2.6", "0.2.6rc1", False),
        ("0.2.6rc1", "0.2.6", True),
        ("weird", "1.0", True),
        ("1.0", "weird", False),
    ],
)
def test_version_comparison(current: str, latest: str, expected: bool) -> None:
    assert link_and_update.compare_versions(current, latest) is expected


class _Response:
    def __init__(self, status_code: int, payload: object = None, *, json_error: bool = False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self) -> object:
        if self._json_error:
            raise ValueError("not json")
        return self._payload


def _opener(response):
    calls: list[tuple[str, dict]] = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return response

    return get, calls


def test_update_check_reports_a_newer_release() -> None:
    get, calls = _opener(_Response(200, {"info": {"version": "99.0.0"}}))
    report = link_and_update.update_check(5.0, opener=get)
    assert calls and calls[0][0] == link_and_update.PYPI_JSON_URL
    assert calls[0][1]["timeout"] == 5.0
    assert calls[0][1]["allow_redirects"] is False
    assert report["latest"] == "99.0.0"
    assert report["update_available"] is True
    assert report["install_command"].startswith("python -m pip install --upgrade")


@pytest.mark.parametrize(
    ("response", "code", "fragment"),
    [
        (_Response(404), "NOT_FOUND", "no project named gofile-tool"),
        (_Response(302), "NETWORK_ERROR", "redirect"),
        (_Response(503), "NETWORK_ERROR", "HTTP 503"),
        (_Response(200, json_error=True), "SCHEMA_ERROR", "non-JSON"),
        (_Response(200, {"info": {}}), "SCHEMA_ERROR", "info.version"),
        (_Response(200, ["not", "a", "mapping"]), "SCHEMA_ERROR", "info.version"),
    ],
)
def test_update_check_failures_are_explicit(response, code: str, fragment: str) -> None:
    get, _ = _opener(response)
    with pytest.raises(GofileError) as failed:
        link_and_update.update_check(5.0, opener=get)
    assert failed.value.code == code
    assert fragment in str(failed.value)


def test_update_check_never_echoes_the_exception_text() -> None:
    def boom(url, **kwargs):
        raise RuntimeError("connection reset for https://user:secret@host")

    with pytest.raises(GofileError) as failed:
        link_and_update.update_check(5.0, opener=boom)
    assert failed.value.code == "NETWORK_ERROR"
    assert "secret" not in str(failed.value)
    assert "RuntimeError" in str(failed.value)


def test_update_check_command_reports_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        link_and_update,
        "update_check",
        lambda timeout=10.0: {
            "current": __version__,
            "latest": __version__,
            "update_available": False,
        },
    )
    envelope, code, _ = engine.run(["update-check", "--json"])
    assert code == 0
    assert envelope["command"] == "update-check"
    assert envelope["data"]["update_available"] is False


def test_update_check_command_rejects_unused_options() -> None:
    envelope, code, _ = engine.run(["update-check", "--recursive", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
