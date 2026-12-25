"""Deterministic chaos tests for disk-full, crash, network-loss, and token rotation."""

from __future__ import annotations

import errno
import io
import os
from pathlib import Path
from typing import Any

import pytest

from gofile_tool.authentication.token_pool import TokenPool
from gofile_tool.errors import GofileError
from gofile_tool.extraction_hardening import ExtractionBudget, extract_regular_file
from gofile_tool.storage.local import LocalStorage
from gofile_tool.storage.s3 import S3Storage
from gofile_tool.storage.sftp import SFTPStorage
from gofile_tool.storage.webdav import WebDAVStorage
from gofile_tool.transfers import envelope


def _enospc(*args: object, **kwargs: object) -> None:
    raise OSError(errno.ENOSPC, "simulated full disk")


def test_local_upload_full_disk_leaves_no_partial_object(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    storage = LocalStorage(tmp_path / "store")
    source = tmp_path / "source"
    source.write_bytes(b"payload")
    monkeypatch.setattr("gofile_tool.storage.local.os.fsync", _enospc)
    with pytest.raises(OSError):
        storage.upload(source, "dir/object")
    assert not storage.exists("dir/object")
    assert list((tmp_path / "store").rglob("*.part")) == []


def test_extraction_power_loss_leaves_no_partial_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("gofile_tool.extraction_hardening.os.fsync", _enospc)
    with pytest.raises(OSError):
        extract_regular_file(
            io.BytesIO(b"payload"), tmp_path / "out", "dir/file", budget=ExtractionBudget()
        )
    root = tmp_path / "out"
    assert not (root / "dir" / "file").exists()
    assert list(root.rglob("*.part")) == []


def test_portable_extraction_power_loss_cleans_temporary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeOS:
        name = "nt"
        O_NOFOLLOW = 0
        O_WRONLY = os.O_WRONLY
        O_CREAT = os.O_CREAT
        O_EXCL = os.O_EXCL
        O_RDONLY = os.O_RDONLY

        def __getattr__(self, name: str) -> Any:
            if name == "fsync":
                return _enospc
            return getattr(os, name)

    root = tmp_path / "out"
    monkeypatch.setattr("gofile_tool.extraction_hardening.os", FakeOS())
    with pytest.raises(OSError):
        extract_regular_file(io.BytesIO(b"payload"), root, "file", budget=ExtractionBudget())
    assert not (root / "file").exists()
    assert list(root.rglob("*.part")) == []


def test_envelope_disk_full_is_atomic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "plain"
    source.write_bytes(b"payload")
    destination = tmp_path / "encrypted"
    monkeypatch.setattr("os.fsync", _enospc)
    with pytest.raises(OSError):
        envelope.encrypt_file(source, destination, passphrases=["pw"])
    assert not destination.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_s3_network_loss_maps_to_network_error(tmp_path: Path) -> None:
    class Failing:
        def put_object(self, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def list_objects_v2(self, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def delete_object(self, **kwargs: Any) -> None:
            raise OSError("connection reset")

    storage = S3Storage("bucket", client=Failing())
    source = tmp_path / "f"
    source.write_bytes(b"x")
    with pytest.raises(GofileError) as caught:
        storage.upload(source, "key")
    assert caught.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError):
        storage.list()
    with pytest.raises(GofileError):
        storage.delete("key")
    marker = GofileError("AUTH_REQUIRED", "sentinel")
    with pytest.raises(GofileError) as caught:
        S3Storage._call("test", lambda: (_ for _ in ()).throw(marker))
    assert caught.value is marker


def test_webdav_network_loss_maps_to_network_error(tmp_path: Path) -> None:
    class Session:
        def put(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def get(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def request(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def delete(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("connection reset")

        def head(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("connection reset")

    storage = WebDAVStorage("https://example.test", session=Session())
    source = tmp_path / "f"
    source.write_bytes(b"x")
    with pytest.raises(GofileError) as caught:
        storage.upload(source, "key")
    assert caught.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError):
        storage.download("key", tmp_path / "out")
    with pytest.raises(GofileError):
        storage.list()
    with pytest.raises(GofileError):
        storage.delete("key")
    with pytest.raises(GofileError):
        storage.exists("key")
    marker = GofileError("AUTH_REQUIRED", "sentinel")
    with pytest.raises(GofileError) as caught:
        WebDAVStorage._call("test", lambda: (_ for _ in ()).throw(marker))
    assert caught.value is marker


def test_sftp_network_loss_maps_to_network_error(tmp_path: Path) -> None:
    class Client:
        def put(self, *args: Any) -> None:
            raise OSError("connection reset")

        def get(self, *args: Any) -> None:
            raise OSError("connection reset")

        def listdir_attr(self, *args: Any) -> None:
            raise OSError("connection reset")

        def remove(self, *args: Any) -> None:
            raise OSError("connection reset")

    storage = SFTPStorage("host", username="user", sftp_client=Client())
    source = tmp_path / "f"
    source.write_bytes(b"x")
    with pytest.raises(GofileError) as caught:
        storage.upload(source, "key")
    assert caught.value.code == "NETWORK_ERROR"
    with pytest.raises(GofileError):
        storage.download("key", tmp_path / "out")
    with pytest.raises(GofileError):
        storage.list()
    with pytest.raises(GofileError):
        storage.delete("key")
    marker = GofileError("AUTH_REQUIRED", "sentinel")
    with pytest.raises(GofileError) as caught:
        SFTPStorage._call("test", lambda: (_ for _ in ()).throw(marker))
    assert caught.value is marker


def test_token_rotation_is_stable_under_repeated_failures() -> None:
    pool = TokenPool(["token-a", "token-b", "token-c"])
    assert pool.current() == "token-a"
    assert pool.rotate("token-a") == "token-b"
    # A stale failure report must not skip the currently healthy token.
    assert pool.rotate("token-a") == "token-b"
    assert pool.rotate("token-b") == "token-c"
    assert pool.rotate() == "token-a"
    single = TokenPool(["only"])
    assert single.rotate("only") == "only"
    assert single.rotate() == "only"
