"""Download region probe: candidate collection, RTT selection, and host rewrite."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import region_probe


def test_candidate_hosts_uniques_and_filters_hostile_names() -> None:
    hosts = region_probe.candidate_hosts(
        "https://store-1.gofile.io/download/abc/f.bin",
        ["store-2", "store-1", "evil.com", "store..x", "UPPER", "with_underscore", ""],
    )
    assert hosts == ["store-1.gofile.io", "store-2.gofile.io"]
    # A non-list servers field must not steer the probe anywhere.
    assert region_probe.candidate_hosts("https://store-1.gofile.io/x", "store-2") == [
        "store-1.gofile.io"
    ]


def test_pick_fastest_host_returns_lowest_rtt() -> None:
    seen: list[str] = []

    def fake_fetch(host: str, timeout: float) -> float:
        seen.append(host)
        return {"store-1.gofile.io": 0.10, "store-2.gofile.io": 0.02}[host]

    chosen = region_probe.pick_fastest_host(
        "https://store-1.gofile.io/download/abc/f.bin",
        ["store-2"],
        end=time.monotonic() + 5,
        session=None,  # type: ignore[arg-type]
        remaining=lambda end: 5.0,
        fetch=fake_fetch,
    )
    assert chosen == "store-2.gofile.io"
    assert sorted(seen) == ["store-1.gofile.io", "store-2.gofile.io"]


def test_pick_fastest_host_degrades_to_none() -> None:
    def boom(host: str, timeout: float) -> float:
        raise OSError("probe fleet unreachable")

    # Every probe failing must keep the original link.
    assert (
        region_probe.pick_fastest_host(
            "https://store-1.gofile.io/x",
            ["store-2"],
            end=time.monotonic() + 5,
            session=None,  # type: ignore[arg-type]
            remaining=lambda end: 5.0,
            fetch=boom,
        )
        is None
    )
    # One candidate = nothing to choose between: no probe at all.
    assert (
        region_probe.pick_fastest_host(
            "https://store-1.gofile.io/x",
            [],
            end=time.monotonic() + 5,
            session=None,  # type: ignore[arg-type]
            remaining=lambda end: 5.0,
            fetch=lambda h, t: 0.0,
        )
        is None
    )
    # The original host already being fastest means no rewrite.
    assert (
        region_probe.pick_fastest_host(
            "https://store-1.gofile.io/x",
            ["store-2"],
            end=time.monotonic() + 5,
            session=None,  # type: ignore[arg-type]
            remaining=lambda end: 5.0,
            fetch=lambda h, t: 0.01 if h == "store-1.gofile.io" else 0.9,
        )
        is None
    )
    # An exhausted deadline skips probing entirely.
    assert (
        region_probe.pick_fastest_host(
            "https://store-1.gofile.io/x",
            ["store-2"],
            end=time.monotonic() - 1,
            session=None,  # type: ignore[arg-type]
            remaining=lambda end: -1.0,
        )
        is None
    )


def test_rewrite_link_host_keeps_path_and_query() -> None:
    rewritten = region_probe.rewrite_link_host(
        "https://store-1.gofile.io/download/abc/f.bin?token=t#frag",
        "store-2.gofile.io",
    )
    assert rewritten == "https://store-2.gofile.io/download/abc/f.bin?token=t#frag"
    with pytest.raises(GofileError):
        region_probe.rewrite_link_host("https://store-1.gofile.io/x", "evil.example.com")
    with pytest.raises(GofileError):
        region_probe.rewrite_link_host("https://store-1.gofile.io/x", "bad_host.gofile.io")


def test_download_wiring_runs_the_probe_and_keeps_the_transfer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--region-probe reaches transfer_one: the picker sees the file's servers list."""
    import hashlib
    import http.server
    import os
    import socketserver
    import threading

    from gofile_tool import Gofile

    payload = os.urandom(64 * 1024)
    md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True

    calls: list[Any] = []
    rewrites: list[str] = []
    choice: dict[str, Any] = {"host": None}

    def recording_pick(link: str, servers: object, **kwargs: Any) -> Any:
        calls.append((link, servers))
        return choice["host"]

    def identity_rewrite(link: str, host: str) -> str:
        rewrites.append(host)
        return link  # keep the loopback link so the transfer still resolves locally

    monkeypatch.setattr(region_probe, "pick_fastest_host", recording_pick)
    monkeypatch.setattr(region_probe, "rewrite_link_host", identity_rewrite)
    with Server(("127.0.0.1", 0), Handler) as srv:
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{port}/f.bin"
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.http.trusted_download_url",
                lambda u: u,
            )
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.transfer.trusted_download_url",
                lambda u: u,
            )
            client = Gofile(token="guest-tok", auth_mode="api")
            client.walk = lambda code, **kw: [  # type: ignore[method-assign]
                {
                    "id": "file-1",
                    "name": "f.bin",
                    "size": len(payload),
                    "md5": md5,
                    "link": url,
                    "servers": ["store-1", "store-2"],
                }
            ]
            # Pass 1: probe picks nothing → the original link is untouched.
            results = client.download("code1", tmp_path / "out", region_probe=True)
            assert len(results) == 1 and results[0]["ok"] is True
            assert (tmp_path / "out" / "f.bin").read_bytes() == payload
            assert calls and calls[0][1] == ["store-1", "store-2"]
            assert rewrites == []
            # Pass 2: the picker chooses a host → the rewrite branch runs.
            choice["host"] = "store-2.gofile.io"
            results = client.download("code1", tmp_path / "out2", region_probe=True)
            assert len(results) == 1 and results[0]["ok"] is True
            assert (tmp_path / "out2" / "f.bin").read_bytes() == payload
            assert rewrites == ["store-2.gofile.io"]
        finally:
            srv.shutdown()


def test_cli_dispatch_passes_region_probe() -> None:
    from gofile_tool.cli import commands, output
    from gofile_tool.cli.parser import build_parser

    captured: dict[str, Any] = {}

    class Client:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            captured.update(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(["download", "abc", "--region-probe"])
    envelope = output.empty_envelope()
    result = commands.execute(Client(), args, None, envelope)
    assert result["failed"] == 0
    assert captured["region_probe"] is True


def test_https_rtt_measures_headers_and_respects_the_budget() -> None:
    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

    class _FakeSession:
        def __enter__(self) -> "_FakeSession":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def get(
            self,
            url: str,
            timeout: float | None = None,
            stream: bool = False,
            allow_redirects: bool = True,
        ) -> _FakeResponse:
            assert url.startswith("https://")
            assert stream is True
            assert timeout is not None and timeout > 0
            # A redirect could leave the *.gofile.io allowlist; the probe must
            # never follow one.
            assert allow_redirects is False
            return _FakeResponse()

    fetch = region_probe._https_rtt(
        session=lambda: _FakeSession(),  # type: ignore[arg-type]
        remaining=lambda end: 5.0,
        end=time.monotonic() + 5,
    )
    rtt = fetch("store-1.gofile.io", 3.0)
    assert isinstance(rtt, float) and rtt >= 0.0

    exhausted = region_probe._https_rtt(
        session=lambda: _FakeSession(),  # type: ignore[arg-type]
        remaining=lambda end: -1.0,
        end=time.monotonic(),
    )
    assert exhausted("store-1.gofile.io", 3.0) is None


def test_existing_destination_is_skipped_before_the_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rerun that would skip must not spend its probe budget (or fail on it).

    Probing ran before the existing-file check, so a near-deadline rerun could
    turn an already-present file into a DEADLINE failure.
    """
    import hashlib
    import http.server
    import os
    import socketserver
    import threading

    from gofile_tool import Gofile

    payload = os.urandom(32 * 1024)
    md5 = hashlib.md5(payload, usedforsecurity=False).hexdigest()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True

    def forbidden_pick(link: str, servers: object, **kwargs: Any) -> Any:
        raise AssertionError("probe must not run for an already-present file")

    monkeypatch.setattr(region_probe, "pick_fastest_host", forbidden_pick)
    with Server(("127.0.0.1", 0), Handler) as srv:
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{port}/skip.bin"
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.http.trusted_download_url",
                lambda u: u,
            )
            monkeypatch.setattr(
                "gofile_tool.transfers.download_worker.transfer.trusted_download_url",
                lambda u: u,
            )
            client = Gofile(token="guest-tok", auth_mode="api")
            client.walk = lambda code, **kw: [  # type: ignore[method-assign]
                {
                    "id": "file-skip",
                    "name": "skip.bin",
                    "size": len(payload),
                    "md5": md5,
                    "link": url,
                    "servers": ["store-1"],
                }
            ]
            out = tmp_path / "out"
            first = client.download("code1", out, region_probe=False)
            assert first and first[0]["ok"] is True
            # Destination exists and is valid: skip without probing.
            second = client.download("code1", out, region_probe=True)
            assert second and second[0]["ok"] is True
            assert second[0].get("skipped") is True
        finally:
            srv.shutdown()
