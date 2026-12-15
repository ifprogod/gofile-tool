"""SFTP storage backend against a fake Paramiko client."""

from __future__ import annotations

import errno
import stat
import sys
import types
from pathlib import Path
from typing import Any, Optional

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.storage.sftp import SFTPStorage


class _SFTPClient:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, local: str, remote: str) -> None:
        self.files[remote] = Path(local).read_bytes()

    def get(self, remote: str, local: str) -> None:
        if remote not in self.files:
            raise FileNotFoundError(errno.ENOENT, remote)
        Path(local).write_bytes(self.files[remote])

    def listdir_attr(self, prefix: str) -> list[Any]:
        if prefix != "." and prefix not in self.files:
            raise FileNotFoundError(errno.ENOENT, prefix)
        return [type("Attr", (), {"filename": "a"})(), type("Attr", (), {"filename": "b"})()]

    def remove(self, key: str) -> None:
        self.files.pop(key, None)

    def stat(self, key: str) -> None:
        if key not in self.files:
            raise FileNotFoundError(errno.ENOENT, key)


def test_sftp_storage_with_fake_client(tmp_path: Path) -> None:
    client = _SFTPClient()
    storage = SFTPStorage("host", username="user", sftp_client=client)
    src = tmp_path / "f"
    src.write_bytes(b"sftp")
    storage.upload(src, "f")
    out = tmp_path / "out"
    storage.download("f", out)
    assert out.read_bytes() == b"sftp"
    assert storage.list() == ["a", "b"]
    # A missing prefix lists as empty; a prefix naming one object lists that key.
    assert storage.list("prefix") == []
    storage.upload(src, "prefix")
    assert storage.list("prefix") == ["prefix/a", "prefix/b"]
    assert storage.exists("f")
    assert not storage.exists("missing")
    storage.delete("f")
    assert not storage.exists("f")
    with pytest.raises(GofileError):
        storage.upload(tmp_path / "missing", "x")
    with pytest.raises(GofileError):
        SFTPStorage("", username="")
    with pytest.raises(GofileError):
        SFTPStorage("host", username="user")._client()


def test_sftp_paramiko_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr("gofile_tool.storage.sftp.importlib.import_module", missing)
    with pytest.raises(GofileError):
        SFTPStorage("host", username="u", allow_unknown_host=True)._client()


def test_sftp_paramiko_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[Any] = []

    class Key:
        def __init__(self, fingerprint: str = "aa:bb") -> None:
            self.fingerprint = fingerprint

        def get_fingerprint(self) -> bytes:
            return bytes.fromhex(self.fingerprint.replace(":", ""))

    class Transport:
        def __init__(self, address: Any) -> None:
            self.address = address
            self.closed = False

        def get_remote_server_key(self) -> Key:
            return Key()

        def connect(self, **kwargs: Any) -> None:
            calls.append(kwargs)

        def close(self) -> None:
            self.closed = True

    class Ed25519Key:
        @staticmethod
        def from_private_key_file(path: str) -> str:
            return "private"

    class SFTPClient:
        @staticmethod
        def from_transport(transport: Any) -> str:
            return "sftp"

    fake = types.SimpleNamespace(
        Transport=Transport,
        Ed25519Key=Ed25519Key,
        SFTPClient=SFTPClient,
    )
    monkeypatch.setitem(sys.modules, "paramiko", fake)  # type: ignore[arg-type]
    keyfile = tmp_path / "key"
    keyfile.write_text("key")
    storage = SFTPStorage(
        "host", username="u", key_filename=str(keyfile), host_key_fingerprint="aabb"
    )
    assert storage._client() == "sftp"
    assert calls[-1]["pkey"] == "private"
    mismatch = SFTPStorage("host", username="u", host_key_fingerprint="ccdd")
    with pytest.raises(GofileError):
        mismatch._client()
    no_fp = SFTPStorage("host", username="u", allow_unknown_host=True)
    assert no_fp._client() == "sftp"
    with pytest.raises(GofileError):
        SFTPStorage("host", username="u")._client()


class _Attr:
    def __init__(self, filename: str, mode: int) -> None:
        self.filename = filename
        self.st_mode = mode


class _Sftp:
    """In-memory SFTP tree; leaves are bytes (regular) or an int mode (special)."""

    def __init__(self, tree: dict[str, Any]) -> None:
        self.tree = tree
        self.files: dict[str, bytes] = {}
        self.include_dots = False
        self.duplicate = False
        self.stat_error: Optional[Exception] = None
        self.list_error: Optional[Exception] = None
        self.get_makes_directory = False

    def _find(self, path: str) -> Any:
        node: Any = self.tree
        for part in [item for item in path.split("/") if item and item != "."]:
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node

    def _mode(self, child: Any) -> int:
        if isinstance(child, dict):
            return stat.S_IFDIR | 0o755
        if isinstance(child, bytes):
            return stat.S_IFREG | 0o644
        return int(child)

    def listdir_attr(self, path: str) -> list[Any]:
        if self.list_error is not None:
            raise self.list_error
        node = self._find(path)
        if not isinstance(node, dict):
            raise FileNotFoundError(errno.ENOENT, path)
        entries = [_Attr(name, self._mode(child)) for name, child in node.items()]
        if self.include_dots:
            entries.extend([_Attr(".", stat.S_IFDIR | 0o755), _Attr("..", stat.S_IFDIR | 0o755)])
        return entries + entries if self.duplicate else entries

    def stat(self, path: str) -> _Attr:
        if self.stat_error is not None:
            raise self.stat_error
        node = self._find(path)
        if node is None:
            raise FileNotFoundError(errno.ENOENT, path)
        return _Attr(path.rsplit("/", 1)[-1], self._mode(node))

    def put(self, local: str, remote: str) -> None:
        self.files[remote] = Path(local).read_bytes()

    def get(self, remote: str, local: str) -> None:
        if remote not in self.files:
            raise FileNotFoundError(errno.ENOENT, remote)
        if self.get_makes_directory:
            Path(local).mkdir()
            return
        Path(local).write_bytes(self.files[remote])

    def remove(self, remote: str) -> None:
        self.files.pop(remote, None)


_SFTP_TREE: dict[str, Any] = {
    "job": {
        "a.tar": b"1",
        "sub": {"deep.bin": b"2"},
        "link": stat.S_IFLNK | 0o777,
        "sock": stat.S_IFSOCK | 0o600,
    },
    "job2": {"b.tar": b"3"},
    "loose.txt": b"4",
}


def test_sftp_list_returns_recursive_regular_files() -> None:
    client = _Sftp(_SFTP_TREE)
    client.include_dots = True
    client.duplicate = True
    storage = SFTPStorage("host", username="user", sftp_client=client)
    assert storage.list() == ["job/a.tar", "job/sub/deep.bin", "job2/b.tar", "loose.txt"]
    assert storage.list("job") == ["job/a.tar", "job/sub/deep.bin"]
    assert storage.list("job/sub") == ["job/sub/deep.bin"]
    assert storage.list("missing") == []
    assert storage.list("loose.txt") == ["loose.txt"]


def test_sftp_transport_failures_are_not_missing_objects(tmp_path: Path) -> None:
    client = _Sftp(_SFTP_TREE)
    storage = SFTPStorage("host", username="user", sftp_client=client)
    assert storage.exists("loose.txt") is True
    assert storage.exists("nope") is False
    client.stat_error = OSError(errno.ECONNRESET, "reset")
    with pytest.raises(GofileError) as stat_failed:
        storage.exists("loose.txt")
    assert stat_failed.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError) as list_failed:
        storage.list("job")
    assert list_failed.value.code == "NETWORK_ERROR"
    client.stat_error = RuntimeError("channel closed")
    with pytest.raises(GofileError) as channel:
        storage.exists("loose.txt")
    assert channel.value.code == "NETWORK_ERROR"
    client.stat_error = None
    client.list_error = OSError(errno.ECONNRESET, "reset")
    with pytest.raises(GofileError) as listing:
        storage.list()
    assert listing.value.code == "NETWORK_ERROR"
    client.list_error = None
    # An unverified host is a policy failure, not a missing object.
    with pytest.raises(GofileError) as policy:
        SFTPStorage("host", username="user").exists("loose.txt")
    assert policy.value.code == "AUTH_REQUIRED"

    source = tmp_path / "src.bin"
    source.write_bytes(b"x")
    link = tmp_path / "src-link.bin"
    link.symlink_to(source)
    with pytest.raises(GofileError) as symlinked:
        storage.upload(link, "k")
    assert symlinked.value.code == "INVALID_INPUT"


def test_sftp_download_is_symlink_safe(tmp_path: Path) -> None:
    client = _Sftp(_SFTP_TREE)
    storage = SFTPStorage("host", username="user", sftp_client=client)
    source = tmp_path / "src.bin"
    source.write_bytes(b"payload")
    storage.upload(source, "obj.bin")
    out = tmp_path / "out.bin"
    assert storage.download("obj.bin", out)["ok"] is True
    assert out.read_bytes() == b"payload"
    assert sorted(item.name for item in tmp_path.iterdir()) == ["out.bin", "src.bin"]

    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"original")
    link = tmp_path / "link.bin"
    link.symlink_to(victim)
    with pytest.raises(GofileError) as caught:
        storage.download("obj.bin", link)
    assert caught.value.code == "UNSAFE_PATH"
    assert victim.read_bytes() == b"original"

    # A client that leaves a directory where the temporary belongs is refused.
    client.get_makes_directory = True
    with pytest.raises(GofileError) as irregular:
        storage.download("obj.bin", tmp_path / "again.bin")
    assert irregular.value.code == "UNSAFE_PATH"
    assert not (tmp_path / "again.bin").exists()
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "link.bin",
        "out.bin",
        "src.bin",
        "victim.txt",
    ]


def test_sftp_transport_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    injected = _Sftp({})
    storage = SFTPStorage("host", username="user", sftp_client=injected)
    storage.close()
    assert storage._sftp is injected  # caller-owned clients are left alone

    transports: list[Any] = []

    class Transport:
        def __init__(self, address: Any) -> None:
            self.closed = False
            transports.append(self)

        def connect(self, **kwargs: Any) -> None:
            if kwargs.get("username") == "boom":
                raise RuntimeError("handshake failed")

        def close(self) -> None:
            self.closed = True

    class SFTPClient:
        @staticmethod
        def from_transport(transport: Any) -> str:
            return f"client-{len(transports)}"

    monkeypatch.setitem(
        sys.modules,
        "paramiko",
        types.SimpleNamespace(Transport=Transport, SFTPClient=SFTPClient),  # type: ignore[arg-type]
    )
    owned = SFTPStorage("host", username="user", allow_unknown_host=True)
    assert owned._client() == "client-1"
    owned.close()
    assert transports[0].closed is True and owned._sftp is None
    owned.close()  # idempotent
    with pytest.raises(RuntimeError, match="handshake failed"):
        SFTPStorage("host", username="boom", allow_unknown_host=True)._client()
    assert transports[1].closed is True
