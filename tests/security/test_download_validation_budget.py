"""Local checksum/skip paths must honor the same cancel/deadline as HTTP I/O."""

import hashlib
import threading
import time
from unittest.mock import Mock

import pytest

from gofile_tool import GofileError


@pytest.mark.parametrize("verify", [False, True])
def test_cancelled_existing_file_cannot_report_success(g, metadata, tmp_path, monkeypatch, verify):
    target = tmp_path / metadata["name"]
    target.write_bytes(b"abc")
    g.cancel_event = threading.Event()
    g.cancel_event.set()
    session = Mock(side_effect=AssertionError("No network permitted"))
    monkeypatch.setattr(g, "session", session)
    result = g._get_one(metadata, tmp_path, verify=verify)
    assert not result["ok"] and result["error"]["code"] == "CANCELLED"
    assert target.read_bytes() == b"abc"
    session.assert_not_called()


@pytest.mark.parametrize("verify", [False, True])
def test_expired_existing_file_cannot_report_success(g, metadata, tmp_path, monkeypatch, verify):
    target = tmp_path / metadata["name"]
    target.write_bytes(b"abc")
    session = Mock(side_effect=AssertionError("No network permitted"))
    monkeypatch.setattr(g, "session", session)
    result = g._get_one(metadata, tmp_path, verify=verify, _end=time.monotonic() - 1)
    assert not result["ok"] and result["error"]["code"] == "DEADLINE"
    assert target.read_bytes() == b"abc"
    session.assert_not_called()


@pytest.mark.parametrize("code", ["CANCELLED", "DEADLINE"])
def test_checksum_loop_checks_budget_between_chunks(g, metadata, tmp_path, monkeypatch, code):
    data = b"a" * (2 << 20)
    metadata.update(size=len(data), md5=hashlib.md5(data).hexdigest())
    target = tmp_path / metadata["name"]
    target.write_bytes(data)
    remaining = Mock(side_effect=[30, GofileError(code, "synthetic budget exhausted")])
    session = Mock(side_effect=AssertionError("No network permitted"))
    monkeypatch.setattr(g, "remaining", remaining)
    monkeypatch.setattr(g, "session", session)
    result = g._get_one(metadata, tmp_path)
    assert not result["ok"] and result["error"]["code"] == code
    assert remaining.call_count == 2
    assert target.read_bytes() == data
    session.assert_not_called()


def test_corrupt_deep_manifest_restarts_download_without_mixing_bytes(
    g, metadata, tmp_path, monkeypatch
):
    from tests.support.http import Response, network

    (tmp_path / "test.bin.part").write_bytes(b"X")
    (tmp_path / "test.bin.part.json").write_bytes(b"[" * 10000 + b"0" + b"]" * 10000)
    session = network(monkeypatch, g, [Response(b"abc")])
    result = g._get_one(metadata, tmp_path)
    assert result["ok"]
    assert "Range" not in session.get.call_args.kwargs["headers"]
    assert (tmp_path / "test.bin").read_bytes() == b"abc"
