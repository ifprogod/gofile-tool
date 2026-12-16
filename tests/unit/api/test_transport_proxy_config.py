"""Validated proxy prefixes and CA bundles preserve create-only network routing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests

from gofile_tool import Gofile, GofileError
from gofile_tool.api.transport import config as transport_config
from gofile_tool.api.transport.client import _PrefixRoutingSession
from gofile_tool.api.transport.config import (
    validated_ca_bundle,
    validated_proxy,
    validated_proxy_prefix,
)
from gofile_tool.authentication import quickjs_provider


def test_forward_proxy_validation_requires_an_explicit_supported_endpoint() -> None:
    assert validated_proxy("http://proxy.example:8080") == "http://proxy.example:8080"
    for value in (
        "ftp://proxy.example:21",
        "http://proxy.example:8080/path",
        "http://proxy.example:8080/?q=1",
        "http://proxy.example",
        "http://[::1:8080",
        8080,
    ):
        with pytest.raises(GofileError):
            validated_proxy(value)


def test_proxy_prefix_validation_normalizes_and_rejects_unsafe_forms() -> None:
    assert validated_proxy_prefix("https://proxy.example/gofile") == (
        "https://proxy.example/gofile/"
    )
    assert validated_proxy_prefix("https://proxy.example/gofile/") == (
        "https://proxy.example/gofile/"
    )
    for value in (
        "http://proxy.example/gofile",
        "https://user:password@proxy.example/gofile",
        "https://proxy.example/gofile/../escape",
        "https://proxy.example/gofile?target=elsewhere",
        "https://proxy.example/gofile#fragment",
        "https://proxy.example:bad/gofile",
        8080,
    ):
        with pytest.raises(GofileError):
            validated_proxy_prefix(value)


def test_new_transport_options_do_not_shift_existing_positional_arguments() -> None:
    client = Gofile("fixture-token", False, False, None, 7, auth_mode="api")
    try:
        assert client.timeout == 7
    finally:
        client.close()


def test_ca_bundle_is_explicitly_validated_and_used_by_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "private-ca.pem"
    bundle.write_bytes(Path(requests.certs.where()).read_bytes())
    assert validated_ca_bundle(bundle) == str(bundle.resolve())
    malformed = tmp_path / "malformed.pem"
    malformed.write_text("not a PEM certificate\n", encoding="ascii")
    empty = tmp_path / "empty.pem"
    empty.touch()
    for value in (tmp_path / "missing.pem", tmp_path, empty, malformed):
        with pytest.raises(GofileError):
            validated_ca_bundle(value)

    class EmptyTrustStore:
        def load_verify_locations(self, *, cafile: str) -> None:
            assert cafile == str(bundle.resolve())

        def get_ca_certs(self) -> list[object]:
            return []

    monkeypatch.setattr(transport_config.ssl, "SSLContext", lambda _protocol: EmptyTrustStore())
    with pytest.raises(GofileError, match="containing CA certificates"):
        validated_ca_bundle(bundle)
    monkeypatch.undo()

    with pytest.raises(GofileError, match="browser token provider"):
        Gofile(token="fixture-token", auth_mode="browser", ca_bundle=bundle)

    client = Gofile(token="fixture-token", auth_mode="api", ca_bundle=bundle)
    try:
        session = client._build_raw_session()
        try:
            assert session.verify == str(bundle)
        finally:
            session.close()
    finally:
        client.close()


def test_quickjs_uses_configured_proxy_prefix_proxy_and_ca_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_bytes(Path(requests.certs.where()).read_bytes())
    calls: list[tuple[str, dict[str, Any]]] = []

    class Response:
        status_code = 200

        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def iter_content(self, _size: int) -> list[bytes]:
            return [b"function generateWT() { return 'fixture'; }"]

    class Session:
        def __init__(self) -> None:
            self.trust_env = True
            self.proxies: dict[str, str] = {}
            self.headers: dict[str, str] = {}
            self.verify: Any = True

        def __enter__(self) -> "Session":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def get(self, url: str, **kwargs: Any) -> Response:
            calls.append((url, kwargs))
            return Response()

    sessions: list[Session] = []

    def make_session() -> Session:
        session = Session()
        sessions.append(session)
        return session

    monkeypatch.setattr(quickjs_provider.requests, "Session", make_session)
    provider = quickjs_provider.QuickJSTokenProvider(
        proxy="http://127.0.0.1:8080",
        proxy_prefix="https://proxy.example/gofile/",
        ca_bundle=str(bundle),
    )
    assert provider._fetch_script(timeout=1.0).startswith(b"function generateWT")
    assert calls[0][0] == "https://proxy.example/gofile/https://gofile.io/js/wt.obf.js"
    assert calls[0][1]["allow_redirects"] is False
    assert sessions[0].trust_env is False
    assert sessions[0].proxies["https"] == "http://127.0.0.1:8080"
    assert sessions[0].verify == str(bundle)


def test_prefix_routing_rewrites_only_at_the_http_transport_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    response = object()

    def fake_send(
        _session: requests.Session, request: requests.PreparedRequest, **kwargs: Any
    ) -> Any:
        seen.append(str(request.url))
        return response

    monkeypatch.setattr(requests.Session, "send", fake_send)
    session = _PrefixRoutingSession("https://proxy.example/gofile/")
    request = requests.Request("GET", "https://api.gofile.io/contents").prepare()
    assert session.send(request) is response
    already_routed = requests.Request(
        "GET", "https://proxy.example/gofile/https://api.gofile.io/contents"
    ).prepare()
    assert session.send(already_routed) is response
    no_url = requests.PreparedRequest()
    assert session.send(no_url) is response
    assert seen == [
        "https://proxy.example/gofile/https://api.gofile.io/contents",
        "https://proxy.example/gofile/https://api.gofile.io/contents",
        "None",
    ]
    session.close()
