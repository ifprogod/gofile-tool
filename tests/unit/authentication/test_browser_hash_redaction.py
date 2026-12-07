"""A worker-provided diagnostic digest must not echo known credentials."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from gofile_tool.authentication.provider import BrowserTokenProvider


@pytest.mark.parametrize(
    "token,wt,proxy,digest",
    [
        ("synthetic-token", "synthetic-wt", None, "synthetic-token"),
        ("1" * 64, "synthetic-wt", None, "1" * 64),
        ("synthetic-token", "2" * 64, None, "2" * 64),
        (
            "synthetic-token",
            "synthetic-wt",
            "http://user:" + "3" * 64 + "@proxy.invalid:8080",
            "3" * 64,
        ),
    ],
)
def test_worker_digest_never_reflects_known_secrets(monkeypatch, token, wt, proxy, digest):
    result = SimpleNamespace(returncode=0, stdout=json.dumps({"wt": wt, "script_sha256": digest}))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    provider = BrowserTokenProvider(proxy=proxy)
    assert provider.get(token) == wt
    assert provider.script_sha256 is None


def test_valid_nonsecret_digest_is_preserved(monkeypatch):
    digest = "f" * 64
    result = SimpleNamespace(
        returncode=0, stdout=json.dumps({"wt": "signed", "script_sha256": digest})
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    provider = BrowserTokenProvider()
    assert provider.get("synthetic-token") == "signed"
    assert provider.script_sha256 == digest


def test_digest_with_proxy_without_credentials(monkeypatch):
    digest = "f" * 64
    result = SimpleNamespace(
        returncode=0, stdout=json.dumps({"wt": "signed", "script_sha256": digest})
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    provider = BrowserTokenProvider(proxy="http://proxy.invalid:8080")
    assert provider.get("synthetic-token") == "signed"
    assert provider.script_sha256 == digest


def test_malformed_proxy_does_not_expose_diagnostic(monkeypatch):
    result = SimpleNamespace(
        returncode=0, stdout=json.dumps({"wt": "signed", "script_sha256": "f" * 64})
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    provider = BrowserTokenProvider(proxy="http://[invalid")
    assert provider.get("synthetic-token") == "signed"
    assert provider.script_sha256 is None


def test_doctor_does_not_publish_worker_echoed_token(monkeypatch):
    from gofile_tool import Gofile
    from gofile_tool.cli.commands import execute
    from gofile_tool.cli.engine import empty_envelope
    from gofile_tool.cli.parser import build_parser

    token = "7" * 64
    result = SimpleNamespace(
        returncode=0, stdout=json.dumps({"wt": "signed", "script_sha256": token})
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    provider = BrowserTokenProvider()
    client = Gofile(token=token, provider=provider)
    output = execute(client, build_parser().parse_args(["doctor"]), None, empty_envelope())
    assert output["website_script_sha256"] is None
    assert token not in json.dumps(output)
