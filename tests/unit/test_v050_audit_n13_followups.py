"""N-13 audit round: control-plane cross-process safety and MCP launcher bind preflight."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import controlplane
from gofile_tool.controlplane import AuditLog, ControlPlane
from gofile_tool.errors import GofileError
from gofile_tool.integrations.mcp import launcher, server

pytest.importorskip("mcp")

from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

# --------------------------------------------------------------------------------------
# controlplane/__init__.py — readers, writers, and principal rollback
# --------------------------------------------------------------------------------------


def _two_record_log(tmp_path: Path) -> Path:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    log.append("bob", "two")
    return path


def test_audit_readers_ignore_a_final_fragment_that_is_still_being_written(tmp_path: Path) -> None:
    """A reader must not report a schema error for a record another process is still writing."""
    path = _two_record_log(tmp_path)
    good = path.read_bytes()
    # A fragment cut inside a multi-byte character is a decode error, not a JSON error.
    for fragment in (b'{"ts": 1, "act', b'{"actor": "\xe1\xbb', b"["):
        path.write_bytes(good + fragment)
        assert AuditLog(path).verify()["records"] == 2
        assert [record["actor"] for record in AuditLog(path).tail(10)] == ["alice", "bob"]
        # Writers stay fail-closed: they refuse to extend a log they cannot fully parse.
        with pytest.raises(GofileError) as caught:
            AuditLog(path).append("carol", "three")
        assert caught.value.code == "SCHEMA_ERROR"

    # A complete but malformed line is a real defect and is still reported to readers.
    path.write_bytes(good + b"{bad}\n")
    with pytest.raises(GofileError) as complete:
        AuditLog(path).verify()
    assert complete.value.code == "SCHEMA_ERROR"


def test_audit_append_terminates_a_record_that_lost_its_newline(tmp_path: Path) -> None:
    """A crash between a record body and its newline must not make the next append corrupt."""
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    first = log.append("alice", "one")
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    second = log.append("bob", "two")
    assert second["prev"] == first["hash"]
    assert path.read_text(encoding="utf-8").count("\n") == 2
    assert log.verify() == {"ok": True, "records": 2, "head": second["hash"]}


def test_audit_constructor_tolerates_only_an_in_flight_fragment(tmp_path: Path) -> None:
    """Opening a log still rejects a malformed complete line, but not a fragment being written."""
    path = tmp_path / "audit.jsonl"
    path.write_text('{"hash": "x"}\nnot json\n', encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        AuditLog(path)
    assert caught.value.code == "SCHEMA_ERROR" and "line 2" in str(caught.value)

    path.write_bytes(b'{"hash": "x"}\n{"ts": 1, "act')
    log = AuditLog(path)
    assert log._last_hash == "x"
    with pytest.raises(GofileError) as refused:
        log.append("alice", "one")
    assert refused.value.code == "SCHEMA_ERROR"


def test_audit_read_tolerates_a_log_removed_between_the_check_and_the_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text('{"hash": "h"}\n', encoding="utf-8")
    real_open = open

    def vanishing(file: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(file) == path:
            raise FileNotFoundError(str(path))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(controlplane, "open", vanishing, raising=False)
    assert AuditLog(path).verify() == {"ok": True, "records": 0, "head": "0" * 64}


def test_audit_filesystem_failures_are_reported_as_gofile_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable = tmp_path / "dir.jsonl"
    unreadable.mkdir()
    with pytest.raises(GofileError) as read_error:
        AuditLog(unreadable).verify()
    assert read_error.value.code == "FILESYSTEM_ERROR"

    # A log that opens and then becomes unreadable fails in the head read of the append.
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append("alice", "one")
    path.unlink()
    path.mkdir()
    with pytest.raises(GofileError) as head_error:
        log.append("bob", "two")
    assert head_error.value.code == "FILESYSTEM_ERROR"
    path.rmdir()

    log = AuditLog(path)
    log.append("alice", "one")
    # The head read succeeds and the write itself fails (no space, read-only file system).
    monkeypatch.setattr(controlplane.os, "fsync", _raise_oserror)
    with pytest.raises(GofileError) as write_error:
        log.append("bob", "two")
    assert write_error.value.code == "FILESYSTEM_ERROR"
    # The bytes reached the file before the durability step failed, so the chain stays valid.
    assert log.verify()["ok"] is True


def _raise_oserror(*args: Any, **kwargs: Any) -> Any:
    raise OSError("no space left on device")


def test_controlplane_rolls_back_a_principal_when_the_audit_append_fails(tmp_path: Path) -> None:
    """A principal whose token was never handed out must not stay behind."""
    audit = tmp_path / "cp.jsonl"
    audit.write_text('{"ts": 1, "act', encoding="utf-8")
    with pytest.raises(GofileError) as caught:
        ControlPlane(audit).add_principal("alice", "viewer")
    assert caught.value.code == "SCHEMA_ERROR"
    assert ControlPlane(audit)._read_store() == {}

    # Once the log is repaired the same command works and the token authenticates.
    audit.write_text("", encoding="utf-8")
    created = ControlPlane(audit).add_principal("alice", "viewer")
    assert ControlPlane(audit).authenticate(created["token"]).role == "viewer"
    assert [record["action"] for record in AuditLog(audit).tail(10)] == ["principal.create"]


def test_controlplane_reports_the_original_error_when_the_rollback_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit = tmp_path / "cp.jsonl"
    audit.write_text('{"ts": 1, "act', encoding="utf-8")
    plane = ControlPlane(audit)
    real_write = ControlPlane._write_store
    calls = {"count": 0}

    def flaky(self: ControlPlane, principals: Any) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise GofileError("FILESYSTEM_ERROR", "disk full")
        real_write(self, principals)

    monkeypatch.setattr(ControlPlane, "_write_store", flaky)
    with pytest.raises(GofileError) as caught:
        plane.add_principal("alice", "viewer")
    # The audit reason wins over the rollback failure, and the undo was attempted.
    assert caught.value.code == "SCHEMA_ERROR"
    assert calls["count"] == 2
    assert list(plane._read_store()) == ["alice"]


# --------------------------------------------------------------------------------------
# controlplane/__init__.py — real processes
# --------------------------------------------------------------------------------------

_WORKER = r"""
import json
import sys

from gofile_tool.controlplane import AuditLog, ControlPlane
from gofile_tool.errors import GofileError

mode, path = sys.argv[1], sys.argv[2]
if mode == "append":
    log = AuditLog(path)
    for index in range(int(sys.argv[4])):
        log.append(sys.argv[3], "stress", index=index, pad="x" * 16384)
elif mode == "add":
    try:
        created = ControlPlane(path).add_principal(sys.argv[3], "viewer")
    except GofileError as exc:
        print(json.dumps({"ok": False, "code": exc.code}))
    else:
        print(json.dumps({"ok": True, **created}))
"""


def _spawn(mode: str, path: Path, *args: str) -> subprocess.Popen[str]:
    env = dict(os.environ)
    # Import the same package the test imports, whatever the working directory is.
    source_root = str(Path(controlplane.__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [source_root, env.get("PYTHONPATH")]))
    return subprocess.Popen(
        [sys.executable, "-c", _WORKER, mode, str(path), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def _finish(processes: list[subprocess.Popen[str]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for process in processes:
        out, err = process.communicate(timeout=120)
        assert process.returncode == 0, err
        if out.strip():
            results.append(json.loads(out))
    return results


def test_audit_append_keeps_one_chain_across_real_processes(tmp_path: Path) -> None:
    """Four writers and a concurrent reader: one unbroken chain, no lost or duplicated record."""
    path = tmp_path / "audit.jsonl"
    writers = [_spawn("append", path, f"writer{index}", "25") for index in range(4)]

    reader_errors: list[BaseException] = []
    stop = threading.Event()

    def read() -> None:
        while not stop.is_set():
            try:
                AuditLog(path).verify()
                AuditLog(path).tail(5)
            except BaseException as exc:  # pragma: no cover - only a regression reaches this
                reader_errors.append(exc)
                return
            time.sleep(0.002)

    reader = threading.Thread(target=read)
    reader.start()
    try:
        _finish(writers)
    finally:
        stop.set()
        reader.join(timeout=30)
    assert reader_errors == []

    log = AuditLog(path)
    assert log.verify() == {"ok": True, "records": 100, "head": log.tail(1)[0]["hash"]}
    seen = sorted((record["actor"], record["details"]["index"]) for record in log.tail(1000))
    assert seen == sorted((f"writer{index}", step) for index in range(4) for step in range(25))


def test_controlplane_add_principal_race_for_one_subject(tmp_path: Path) -> None:
    """Only one process may create a subject, and the loser must see COLLISION, not a duplicate."""
    path = tmp_path / "cp.jsonl"
    processes = [_spawn("add", path, "alice") for _ in range(4)]
    results = _finish(processes)
    assert sorted(result["ok"] for result in results) == [False, False, False, True]
    assert {result["code"] for result in results if not result["ok"]} == {"COLLISION"}

    plane = ControlPlane(path)
    principals = plane._read_store()
    assert list(principals) == ["alice"] and principals["alice"].role == "viewer"
    winner = next(result for result in results if result["ok"])
    assert plane.authenticate(winner["token"]).subject == "alice"
    assert [record["action"] for record in plane.audit.tail(10)] == ["principal.create"]


def test_controlplane_add_principal_keeps_every_distinct_subject(tmp_path: Path) -> None:
    """Concurrent creators of different subjects must not lose each other's store update."""
    path = tmp_path / "cp.jsonl"
    subjects = [f"user{index}" for index in range(4)]
    results = _finish([_spawn("add", path, subject) for subject in subjects])
    assert all(result["ok"] for result in results)

    plane = ControlPlane(path)
    assert sorted(plane._read_store()) == subjects
    assert sorted(plane.authenticate(result["token"]).subject for result in results) == subjects
    assert len(plane.audit.tail(10)) == 4


# --------------------------------------------------------------------------------------
# integrations/mcp/launcher.py — host validation, bind preflight, DNS-rebinding protection
# --------------------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _fake_server(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    class Fake:
        def run(self, *, transport: str, **kwargs: Any) -> None:
            captured.update(transport=transport, **kwargs)

    monkeypatch.setattr(server, "create_server", lambda *a, **kw: Fake())
    return captured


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
    assert [launcher._valid_host(host) for host in valid] == [True] * len(valid)
    assert [launcher._valid_host(host) for host in invalid] == [False] * len(invalid)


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

    monkeypatch.setattr(launcher.socket, "getaddrinfo", unresolvable)
    assert launcher.main([*base, "--host", "no-such-host.invalid"]) == 2
    assert "cannot be resolved" in capsys.readouterr().err

    monkeypatch.setattr(launcher.socket, "getaddrinfo", lambda *a, **kw: [])
    assert launcher.main([*base, "--host", "no-such-host.invalid"]) == 2
    assert "cannot be resolved" in capsys.readouterr().err

    # An address that exists but cannot be bound (IPv6 unavailable) fails the same way.
    def ipv6_only(*args: Any, **kwargs: Any) -> Any:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", int(args[1])))]

    monkeypatch.setattr(launcher.socket, "getaddrinfo", ipv6_only)
    monkeypatch.setattr(launcher.socket, "socket", _raise_oserror)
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
        patch.setattr(launcher.socket, "getaddrinfo", one_address)
        patch.setattr(launcher.socket, "socket", make_socket)
        assert launcher._preflight_bind("::1", 443) is None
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
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", port)),
            ]

        monkeypatch.setattr(launcher.socket, "getaddrinfo", two_addresses)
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
    default = launcher._transport_security("127.0.0.1")
    assert isinstance(default, TransportSecuritySettings)
    assert default.enable_dns_rebinding_protection is True
    assert default.allowed_hosts == ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    assert default.allowed_origins == [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
    ]

    # Another address in 127.0.0.0/8 is protected here, not left to the SDK default.
    other = launcher._transport_security("127.0.0.2")
    assert other is not None and other.enable_dns_rebinding_protection is True
    assert "127.0.0.2:*" in other.allowed_hosts and "http://127.0.0.2:*" in other.allowed_origins

    # A non-loopback bind keeps the SDK default and is warned about.
    assert launcher._transport_security("0.0.0.0") is None
    assert launcher.main([*base, "--host", "0.0.0.0"]) == 0
    assert captured["transport_security"] is None
    assert "bound to 0.0.0.0" in capsys.readouterr().err

    assert launcher.main([*base, "--host", "127.0.0.1"]) == 0
    security = captured["transport_security"]
    assert isinstance(security, TransportSecuritySettings)
    assert security.enable_dns_rebinding_protection is True
    assert capsys.readouterr().err == ""
