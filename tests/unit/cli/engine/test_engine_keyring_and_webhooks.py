"""CLI engine: keyring resolution, adaptive rate, and webhook paths."""

from __future__ import annotations

from typing import Any

import pytest

from gofile_tool.cli import engine
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError


def test_engine_keyring_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "gofile_tool.authentication.keyring_store.get_keyring_secret",
        lambda spec: f"token-for:{spec}",
    )
    args = build_parser().parse_args(["download", "abc", "--token-keyring", "acct"])
    engine._resolve_token(args)
    assert args.token == "token-for:gofile-tool:acct"


@pytest.mark.parametrize("flag", ["--token-pool", "--token-keyring"])
def test_worker_stdin_token_conflicts_with_pool_and_keyring(flag: str) -> None:
    args = build_parser().parse_args(["info", "abc", flag, "source"])
    with pytest.raises(GofileError) as error:
        engine._resolve_token(args, token_override="stdin-token")
    assert error.value.code == "INVALID_INPUT"


def test_engine_adaptive_rate_and_webhook_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    created: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            created.update(kwargs)
            self.token = kwargs.get("token")
            self.token_callback: Any = None
            self.warnings: list[str] = []

        def close(self) -> None:
            return None

    sent: list[tuple[str, str, dict[str, Any], str | None]] = []
    monkeypatch.setattr(engine.runner, "Gofile", FakeClient)
    monkeypatch.setattr(engine.runner, "execute", lambda *a, **k: {"done": True})
    monkeypatch.setattr(
        "gofile_tool.jobs.webhooks.send_webhook",
        lambda url, event, envelope, signing_key=None: sent.append(
            (url, event, envelope, signing_key)
        ),
    )
    monkeypatch.setenv("GFT_HOOK_SECRET", "secret")
    envelope, code, _ = engine.run(
        [
            "download",
            "abc",
            "--adaptive-rate",
            "--webhook-url",
            "https://example.com/hook",
            "--webhook-secret-env",
            "GFT_HOOK_SECRET",
        ]
    )
    assert code == 0 and envelope["ok"] is True
    assert created["adaptive_rate"] is True
    assert sent[0][0] == "https://example.com/hook"
    assert sent[0][1] == "gft.download.completed"
    assert sent[0][3] == "secret"

    monkeypatch.delenv("GFT_HOOK_SECRET", raising=False)
    envelope, code, _ = engine.run(
        [
            "download",
            "abc",
            "--webhook-url",
            "https://example.com/hook",
            "--webhook-secret-env",
            "GFT_HOOK_SECRET",
        ]
    )
    assert code != 0
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_engine_max_rps_is_forwarded_to_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    created: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            created.update(kwargs)
            self.token = kwargs.get("token")
            self.token_callback: Any = None
            self.warnings: list[str] = []

        def close(self) -> None:
            return None

    monkeypatch.setattr(engine.runner, "Gofile", FakeClient)
    monkeypatch.setattr(engine.runner, "execute", lambda *a, **k: {"done": True})
    envelope, code, _ = engine.run(["download", "abc", "--max-rps", "5"])
    assert code == 0 and envelope["ok"] is True
    assert created["max_rps"] == 5
