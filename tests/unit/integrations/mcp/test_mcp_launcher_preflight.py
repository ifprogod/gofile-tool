"""MCP HTTP launcher: host validation, bind preflight, and DNS-rebinding protection."""

from __future__ import annotations

import socket
import stat
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

from gofile_tool.errors import GofileError  # noqa: E402
from gofile_tool.integrations.mcp import launcher, launcher_policy, server  # noqa: E402

# --------------------------------------------------------------------------------------
# integrations/mcp/launcher.py: host validation, bind preflight, DNS-rebinding protection
# --------------------------------------------------------------------------------------


def _raise_oserror(*args: Any, **kwargs: Any) -> Any:
    raise OSError("no space left on device")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _second_loopback(port: int) -> tuple[int, tuple[str, int]]:
    """Return a second loopback address this host can bind (macOS has no `127.0.0.2`)."""
    for family, host in ((socket.AF_INET, "127.0.0.2"), (socket.AF_INET6, "::1")):
        try:
            probe = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            continue
        with probe:
            try:
                probe.bind((host, port))
            except OSError:
                continue
        return family, (host, port)
    pytest.skip("no second loopback address on this host")


def _fake_server(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured.update(transport=transport, **kwargs)

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    return captured


def test_launcher_supports_version_without_a_read_root(capsys: pytest.CaptureFixture[str]) -> None:
    from gofile_tool import __version__

    with pytest.raises(SystemExit) as stopped:
        launcher.main(["--version"])
    assert stopped.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_launcher_host_validation_table() -> None:
    valid = (
        "127.0.0.1",
        "::1",
        "2001:db8::1",
        "localhost",
        "example.com",
        "a-b.c-d.",
        "x",
        "1.2.3.4",
    )
    invalid = (
        "",
        "a b",
        "a/b",
        "a:b",
        "bad_host",
        "-a",
        "a-",
        "a..b",
        "h" * 254,
        "127.0.0.1:80",
        "[::1]",
    )
    assert [launcher_policy._valid_host(host) for host in valid] == [True] * len(valid)
    assert [launcher_policy._valid_host(host) for host in invalid] == [False] * len(invalid)


def test_launcher_reports_unresolvable_and_unbindable_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake_server(monkeypatch)
    root = tmp_path / "read"
    root.mkdir()
    base = ["--read-root", str(root), "--transport", "streamable-http", "--port", str(_free_port())]

    # A syntactically valid name that does not resolve is a policy error, not a bare exit.
    def unresolvable(*args: Any, **kwargs: Any) -> Any:
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(launcher_policy.socket, "getaddrinfo", unresolvable)
    assert launcher.main([*base, "--host", "no-such-host.invalid"]) == 2
    assert "cannot be resolved" in capsys.readouterr().err

    monkeypatch.setattr(launcher_policy.socket, "getaddrinfo", lambda *a, **kw: [])
    assert launcher.main([*base, "--host", "no-such-host.invalid"]) == 2
    assert "cannot be resolved" in capsys.readouterr().err

    # An address that exists but cannot be bound (IPv6 unavailable) fails the same way.
    def ipv6_only(*args: Any, **kwargs: Any) -> Any:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", int(args[1])))]

    monkeypatch.setattr(launcher_policy.socket, "getaddrinfo", ipv6_only)
    monkeypatch.setattr(launcher_policy.socket, "socket", _raise_oserror)
    assert launcher.main([*base, "--host", "::1"]) == 2
    assert "cannot bind ::1" in capsys.readouterr().err
    monkeypatch.undo()

    # A port that is already taken is reported before the server is started.
    port = _free_port()
    holder = socket.socket()
    holder.bind(("127.0.0.1", port))
    try:
        assert (
            launcher.main(
                [
                    "--read-root",
                    str(root),
                    "--transport",
                    "streamable-http",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ]
            )
            == 2
        )
        assert f"cannot bind 127.0.0.1:{port}" in capsys.readouterr().err
    finally:
        holder.close()


def test_launcher_preflight_sets_the_ipv6_only_option(tmp_path: Path) -> None:
    """An IPv6 endpoint is bound with `IPV6_V6ONLY`, like the HTTP server does."""

    class FakeSocket:
        def __init__(self) -> None:
            self.options: list[tuple[int, int, int]] = []
            self.address: Any = None
            self.closed = False

        def setsockopt(self, level: int, option: int, value: int) -> None:
            self.options.append((level, option, value))

        def bind(self, address: Any) -> None:
            self.address = address

        def close(self) -> None:
            self.closed = True

    created: list[FakeSocket] = []

    def make_socket(family: int, socktype: int, proto: int) -> FakeSocket:
        assert (family, socktype) == (socket.AF_INET6, socket.SOCK_STREAM)
        created.append(FakeSocket())
        return created[-1]

    def one_address(*args: Any, **kwargs: Any) -> Any:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 443))]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(launcher_policy.socket, "getaddrinfo", one_address)
        patch.setattr(launcher_policy.socket, "socket", make_socket)
        assert launcher_policy._preflight_bind("::1", 443) is None
    assert created[0].options == [
        (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1),
        (socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1),
    ]
    assert created[0].address == ("::1", 443) and created[0].closed is True


def test_launcher_preflight_accepts_the_second_resolved_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Like the HTTP server, the preflight binds the first address that works."""
    captured = _fake_server(monkeypatch)
    root = tmp_path / "read"
    root.mkdir()
    port = _free_port()
    holder = socket.socket()
    holder.bind(("127.0.0.1", port))
    try:

        def two_addresses(*args: Any, **kwargs: Any) -> Any:
            family, address = _second_loopback(port)
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (family, socket.SOCK_STREAM, 6, "", address),
            ]

        monkeypatch.setattr(launcher_policy.socket, "getaddrinfo", two_addresses)
        assert (
            launcher.main(
                [
                    "--read-root",
                    str(root),
                    "--transport",
                    "streamable-http",
                    "--host",
                    "localhost",
                    "--port",
                    str(port),
                ]
            )
            == 0
        )
        assert captured["host"] == "localhost" and captured["port"] == port
    finally:
        holder.close()


def test_launcher_enables_dns_rebinding_protection_for_every_loopback_bind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured = _fake_server(monkeypatch)
    root = tmp_path / "read"
    root.mkdir()
    port = _free_port()
    base = ["--read-root", str(root), "--transport", "streamable-http", "--port", str(port)]

    # The three hosts the SDK protects by itself.
    default = launcher_policy._transport_security("127.0.0.1")
    assert isinstance(default, TransportSecuritySettings)
    assert default.enable_dns_rebinding_protection is True
    assert default.allowed_hosts == ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    assert default.allowed_origins == [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
    ]

    # Another address in 127.0.0.0/8 is protected here, not left to the SDK default.
    other = launcher_policy._transport_security("127.0.0.2")
    assert other is not None and other.enable_dns_rebinding_protection is True
    assert "127.0.0.2:*" in other.allowed_hosts and "http://127.0.0.2:*" in other.allowed_origins

    # A non-loopback bind keeps the SDK default and is warned about.
    assert launcher_policy._transport_security("0.0.0.0") is None
    assert launcher.main([*base, "--host", "0.0.0.0"]) == 0
    assert captured["transport_security"] is None
    assert "bound to 0.0.0.0" in capsys.readouterr().err

    assert launcher.main([*base, "--host", "127.0.0.1"]) == 0
    security = captured["transport_security"]
    assert isinstance(security, TransportSecuritySettings)
    assert security.enable_dns_rebinding_protection is True
    assert capsys.readouterr().err == ""


def test_launcher_policy_redacts_credentials_from_startup_errors() -> None:
    """A startup error must never echo a bearer token, a token= pair, or proxy userinfo."""
    assert launcher_policy.redact("Bearer abcdef1234567890") == "Bearer <redacted>"
    assert launcher_policy.redact("token=SECRETVALUE rejected") == "token=<redacted> rejected"
    assert launcher_policy.redact("password: hunter2 rejected") == "password=<redacted> rejected"
    assert launcher_policy.redact("http://user:pass@proxy:8080 refused") == (
        "http://<redacted>@proxy:8080 refused"
    )
    # Diagnostics that merely mention the word stay readable: no separator, no secret.
    for plain in (
        "--http-token-file: token file must not be a symlink",
        "GFT_MCP_HTTP_TOKEN must be 1..8192 printable ASCII characters",
        "Invalid MCP policy: --port must be between 1 and 65535",
    ):
        assert launcher_policy.redact(plain) == plain


def test_launcher_startup_failure_prints_redacted_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The `_build_server` failure path reports the reason without the resolved secret."""
    secret = "ghp_" + "s" * 32
    monkeypatch.setenv("GFT_MCP_HTTP_TOKEN", secret)

    def _refuse(*args: Any, **kwargs: Any) -> Any:
        raise GofileError("AUTH_REQUIRED", f"client refused token={secret}")

    monkeypatch.setattr(launcher, "_build_server", _refuse)
    code = launcher.main(
        [
            "--transport",
            "streamable-http",
            "--read-root",
            str(tmp_path),
            "--max-plan-files",
            "10",
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert secret not in captured.err
    assert "token=<redacted>" in captured.err


def test_policy_error_is_printed_without_the_resolved_bearer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A rejected policy prints its reason even when a bearer token is configured.

    Regression guard for CodeQL `py/clear-text-logging-sensitive-data` (alert #34): the token
    used to travel back from the policy layer in the same tuple as the error message, so the
    printed sentence was a taint sink even though `redact()` was applied to it. Validation and
    resolution are separate calls now, and the resolved value is the only thing the second one
    hands back.
    """
    secret = "gft_" + "t" * 40
    monkeypatch.setenv("GFT_MCP_HTTP_TOKEN", secret)
    code = launcher.main(
        ["--transport", "streamable-http", "--read-root", str(tmp_path), "--port", "70000"]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "--port must be between 1 and 65535" in captured.err
    assert secret not in captured.err


def test_unusable_token_file_prints_the_prefixed_reason_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreadable token file fails startup with the flag name, never with its contents."""
    monkeypatch.delenv("GFT_MCP_HTTP_TOKEN", raising=False)
    secret = "gft_" + "u" * 32
    token_file = tmp_path / "http.token"
    token_file.write_text(secret, encoding="ascii")
    token_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
    link = tmp_path / "link.token"
    link.symlink_to(token_file)
    code = launcher.main(
        [
            "--transport",
            "streamable-http",
            "--read-root",
            str(tmp_path),
            "--http-token-file",
            str(link),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "--http-token-file: Token file must not be a symlink" in captured.err
    assert secret not in captured.err
