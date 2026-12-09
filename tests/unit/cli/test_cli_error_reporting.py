"""CLI error envelopes for token export, batch input, value files, and upload-tree."""

from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.cli import engine
from gofile_tool.cli.extended_commands import read_targets
from gofile_tool.integrations.mcp import policy


@pytest.fixture
def job(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "nested").mkdir()
    (root / "nested/file").write_bytes(b"abc")
    client = Gofile(token="owner", auth_mode="api")
    client.info = Mock(side_effect=lambda code, **kw: {"data": dict(type="folder", id="dest")})
    client.request = Mock(return_value={"data": {"id": "folder1"}})

    def upload(path, **kw):
        import hashlib

        data = path.read_bytes()
        return dict(
            ok=True,
            file_id="file1",
            size=len(data),
            md5=hashlib.md5(data).hexdigest(),
            sha256=hashlib.sha256(data).hexdigest(),
            verified_remote=True,
        )

    client.upload = Mock(side_effect=upload)
    return client, root, tmp_path / "job", {}


def test_export_token_existing_reports_collision(tmp_path):
    path = tmp_path / "token"
    path.write_text("keep")
    envelope, code, _ = engine.run(["upload", "fixture", "--export-token", str(path)])
    assert code == 2
    assert envelope["error"]["code"] == "COLLISION"
    assert "create-only" in envelope["error"]["message"]
    assert str(path) in envelope["error"]["message"]
    assert path.read_text() == "keep"


def test_export_token_missing_directory(tmp_path):
    envelope, code, _ = engine.run(
        ["upload", "fixture", "--export-token", str(tmp_path / "missing" / "token")]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "not found" in envelope["error"]["message"].lower()
    assert str(tmp_path / "missing" / "token") in envelope["error"]["message"]


def test_permission_denied_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(
        engine.os, "open", Mock(side_effect=PermissionError(13, "Permission denied"))
    )
    envelope, code, _ = engine.run(["upload", "fixture", "--export-token", str(tmp_path / "t")])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["message"].startswith("Permission denied")


def test_directory_instead_of_file_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(
        engine.os, "open", Mock(side_effect=IsADirectoryError(21, "Is a directory"))
    )
    envelope, code, _ = engine.run(["upload", "fixture", "--export-token", str(tmp_path / "t")])
    assert code == 2
    assert "directory" in envelope["error"]["message"]


def test_other_oserror_maps_to_filesystem_error(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.os, "open", Mock(side_effect=OSError(5, "I/O error")))
    envelope, code, _ = engine.run(["upload", "fixture", "--export-token", str(tmp_path / "t")])
    assert code == 6
    assert envelope["error"]["code"] == "FILESYSTEM_ERROR"
    assert "I/O error" in envelope["error"]["message"]


def test_value_error_keeps_invalid_input_with_detail(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.runner, "Gofile", Mock(side_effect=ValueError("bad number")))
    envelope, code, _ = engine.run(["doctor", "--export-token", str(tmp_path / "t")])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["message"] == "Invalid input: bad number"


def test_batch_line_of_exactly_8192_chars_accepted(tmp_path):
    file = tmp_path / "targets"
    file.write_text("a" * 8192 + "\n")
    assert read_targets(file) == ["a" * 8192]


def test_batch_line_of_8193_chars_rejected(tmp_path):
    file = tmp_path / "targets"
    file.write_text("a" * 8193 + "\n")
    with pytest.raises(GofileError) as error:
        read_targets(file)
    assert error.value.code == "INVALID_INPUT"
    assert "8192" in str(error.value)


def test_batch_line_crlf_8192_chars_accepted(tmp_path):
    file = tmp_path / "targets"
    file.write_bytes(b"a" * 8192 + b"\r\nnext\n")
    assert read_targets(file) == ["a" * 8192, "next"]


def test_value_file_invalid_json_names_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(Gofile, "manage", Mock(return_value={"status": "ok"}))
    file = tmp_path / "value.json"
    file.write_text("{bad")
    envelope, code, _ = engine.run(["rename", "abc", "--value-file", str(file)])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--value-file" in envelope["error"]["message"]
    assert str(file) in envelope["error"]["message"]


def test_upload_tree_requires_folder_id(job):
    client, root, directory, _ = job
    with pytest.raises(GofileError) as error:
        client.upload_tree(root, None, directory)
    assert error.value.code == "INVALID_INPUT"
    assert "destination folder" in str(error.value).lower()


def test_upload_tree_createfolder_without_id(job):
    client, root, directory, _ = job
    client.request = Mock(return_value={"data": {}})
    result = client.upload_tree(root, "dest", directory)
    assert result["failed"] == 1
    assert result["error"]["code"] == "SCHEMA_ERROR"
    assert "no ID" in result["error"]["message"]


def test_journal_summary_missing_journal(tmp_path):
    with pytest.raises(GofileError) as error:
        policy.journal_summary(tmp_path)
    assert error.value.code == "NOT_FOUND"


def test_configured_root_accepts_dotdot_path(tmp_path):
    assert policy.configured_root(tmp_path / "x" / "..") == policy.configured_root(tmp_path)


def test_doctor_reports_unavailable_website_provider():
    from gofile_tool.cli import commands
    from gofile_tool.cli.parser import build_parser

    client = Gofile(token="owner")
    provider = Mock()
    provider.get.side_effect = GofileError("WEBSITE_TOKEN_UNAVAILABLE", "missing browser")
    client.provider = provider
    args = build_parser().parse_args(["doctor"])
    data = commands.execute(client, args, None, {})
    assert data["website_token_provider"] == "unavailable"
    assert data["website_token_error"]["code"] == "WEBSITE_TOKEN_UNAVAILABLE"


def test_value_and_value_file_conflict_rejected(tmp_path):
    file = tmp_path / "v.json"
    file.write_text('"x"')
    envelope, code, _ = engine.run(["rename", "abc", "--value", '"x"', "--value-file", str(file)])
    assert code == 2
    assert "not both" in envelope["error"]["message"]


def test_export_token_force_overwrites(tmp_path, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "owner")
    monkeypatch.setattr(Gofile, "upload", lambda *a, **kw: {"ok": True, "file_id": "x"})
    path = tmp_path / "token"
    path.write_text("old")
    envelope, code, _ = engine.run(["upload", "fixture", "--export-token", str(path), "--force"])
    assert code == 0 and envelope["ok"]
    assert path.read_text() == "owner\n"


def test_export_token_ignored_on_dry_run_warns(tmp_path):
    source = tmp_path / "data"
    source.write_text("abc")
    path = tmp_path / "token"
    envelope, code, _ = engine.run(["up", str(source), "--dry-run", "--export-token", str(path)])
    assert code == 0 and envelope["ok"]
    assert any("--export-token is ignored" in w for w in envelope["warnings"])
    assert not path.exists()
