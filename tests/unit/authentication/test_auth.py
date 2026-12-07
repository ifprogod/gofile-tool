import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gofile_tool.authentication.provider import BrowserTokenProvider
from gofile_tool.errors import GofileError


@pytest.mark.parametrize(
    "bad",
    [
        {"returncode": 1, "stdout": "{}"},
        {"returncode": 0, "stdout": "not-json"},
        {"returncode": 0, "stdout": '{"wt": ""}'},
        {"returncode": 0, "stdout": json.dumps({"wt": "x" * 4097})},
    ],
)
def test_provider_invalid_response(monkeypatch, bad):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(**bad))
    with pytest.raises(GofileError) as e:
        BrowserTokenProvider().get("private-token")
    assert e.value.code == "WEBSITE_TOKEN_UNAVAILABLE" and "private-token" not in str(e.value)


def test_provider_timeout(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("browser", 1))
    )
    with pytest.raises(GofileError):
        BrowserTokenProvider().get("token", timeout=1)


def test_provider_cache_hash_and_sandbox_default(monkeypatch):
    run = Mock(
        return_value=SimpleNamespace(
            returncode=0, stdout=json.dumps({"wt": "signed", "script_sha256": "f" * 64})
        )
    )
    monkeypatch.setattr(subprocess, "run", run)
    p = BrowserTokenProvider()
    assert p.get("token") == "signed"
    assert p.get("token") == "signed"
    assert run.call_count == 1 and p.script_sha256 == "f" * 64
    assert json.loads(run.call_args.kwargs["input"])["sandbox"] is True
    p.invalidate()
    p.get("token")
    assert run.call_count == 2
    p.get("different")
    assert run.call_count == 3


def test_provider_expired_cache_refreshes(monkeypatch):
    from gofile_tool.authentication import provider as auth

    clock = [10000]
    monkeypatch.setattr(auth.time, "time", lambda: clock[0])
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout='{"wt":"signed"}'))
    monkeypatch.setattr(subprocess, "run", run)
    p = BrowserTokenProvider()
    p.get("token")
    clock[0] += 601
    p.get("token")
    assert run.call_count == 2
