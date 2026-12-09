"""S3 gateway auth environment splits the access key from the secret."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


def test_s3_gateway_auth_env_splits_access_key_and_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from gofile_tool.cli import command_handlers as handlers

    captured: dict[str, Any] = {}

    class _Server:
        server_address = ("127.0.0.1", 1234)

        def serve_forever(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    def factory(client: Any, target: str, **kwargs: Any) -> _Server:
        captured.update(kwargs)
        return _Server()

    monkeypatch.setattr("gofile_tool.gateways.create_s3_gateway", factory)

    def serve(secret: str) -> dict[str, Any]:
        monkeypatch.setenv("GFT_AUDIT_GW_AUTH", secret)
        return handlers.run_serve_command(
            object(),
            SimpleNamespace(
                protocol="s3",
                bind_host="127.0.0.1",
                port=0,
                target="root",
                gateway_auth_env="GFT_AUDIT_GW_AUTH",
                key_env=None,
                identity_key_env=None,
                bucket="b",
                serve_requests=0,
            ),
            None,
        )

    assert serve("AKIAEXAMPLE:super/secret+key")["protocol"] == "s3"
    assert captured["access_key"] == "AKIAEXAMPLE"
    assert captured["secret_key"] == "super/secret+key"

    serve("AKIAONLY")
    assert captured["access_key"] == "AKIAONLY"
    assert captured["secret_key"] is None
