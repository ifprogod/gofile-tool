"""A region picks only documented hosts; arbitrary URLs are never accepted."""

from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from tests.support.http import Response, network


@pytest.mark.parametrize(
    "region,host",
    [
        ("eu-par", "upload-eu-par.gofile.io"),
        ("na-phx", "upload-na-phx.gofile.io"),
        ("na-nyc", "upload-na-nyc.gofile.io"),
        ("ap-sgp", "upload-ap-sgp.gofile.io"),
        ("ap-hkg", "upload-ap-hkg.gofile.io"),
        ("ap-tyo", "upload-ap-tyo.gofile.io"),
        ("ap-syd", "upload-ap-syd.gofile.io"),
        ("sa-sao", "upload-sa-sao.gofile.io"),
    ],
)
def test_regional_upload_uses_fixed_endpoint(monkeypatch, tmp_path, region, host):
    client = Gofile(token="test-owner", upload_region=region)
    session = network(monkeypatch, client, [])
    session.post.return_value = Response(payload={"status": "ok", "data": {"id": "file-id"}})
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    assert client.upload(source)["ok"]
    assert session.post.call_args.args[0] == f"https://{host}/uploadfile"
    assert session.post.call_args.kwargs["allow_redirects"] is False


@pytest.mark.parametrize(
    "region", ["https://evil.example", "ap-sgp.gofile.io", "../ap-sgp", "", None, 123, []]
)
def test_invalid_region_rejected_without_network(region):
    with pytest.raises(GofileError) as exc:
        Gofile(token="test-owner", upload_region=region)
    assert exc.value.code == "INVALID_INPUT"


def test_cli_passes_region_to_client_without_network(monkeypatch, tmp_path):
    monkeypatch.setenv("GOFILE_TOKEN", "test-owner")
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    upload = Mock(return_value={"ok": True})
    monkeypatch.setattr(Gofile, "upload", upload)
    result, code, _ = run(["upload", str(source), "--upload-region", "ap-sgp"])
    assert code == 0 and result["ok"]
    created = []
    original_init = Gofile.__init__

    def capture(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        created.append(self.upload_region)

    monkeypatch.setattr(Gofile, "__init__", capture)
    assert run(["upload", str(source), "--upload-region", "ap-sgp"])[1] == 0
    assert created == ["ap-sgp"]


def test_non_upload_cli_rejects_region_before_side_effect(monkeypatch, tmp_path):
    created = Mock()
    monkeypatch.setattr("gofile_tool.cli.engine.runner.Gofile", created)
    export = tmp_path / "token"
    result, code, _ = run(["account", "--upload-region", "ap-sgp", "--export-token", str(export)])
    assert code == 2 and result["error"]["code"] == "INVALID_INPUT"
    created.assert_not_called()
    assert not export.exists()


def test_auto_uses_existing_upload_endpoint(fake_service, tmp_path):
    _, state = fake_service
    source = tmp_path / "file"
    source.write_bytes(b"abc")
    assert Gofile(token="test-owner", upload_region="auto").upload(source)["ok"]
    assert state["uploads"] == ["uploaded0"]


def test_recursive_upload_uses_selected_region(monkeypatch, tmp_path):
    import hashlib

    root = tmp_path / "source"
    root.mkdir()
    (root / "file").write_bytes(b"abc")
    client = Gofile(token="test-owner", auth_mode="api", upload_region="ap-sgp")
    monkeypatch.setattr(
        client, "info", Mock(return_value={"data": {"id": "dest", "type": "folder"}})
    )
    session = network(monkeypatch, client, [])
    session.post.return_value = Response(
        payload={
            "status": "ok",
            "data": {"id": "file-id", "size": 3, "md5": hashlib.md5(b"abc").hexdigest()},
        }
    )
    result = client.upload_tree(root, "dest", tmp_path / "job")
    assert result["failed"] == 0 and result["completed"] == 1
    assert session.post.call_args.args[0] == "https://upload-ap-sgp.gofile.io/uploadfile"
