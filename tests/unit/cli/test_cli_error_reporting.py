"""Regression tests for 0.2.1: precise error reporting and boundary fixes.

Covers: engine filesystem/ValueError mapping (including --export-token
create-only collisions), batch line length off-by-one, --value-file JSON
diagnostics, recursive upload destination checks, MCP journal/root policy
and transport error wording.
"""

import json
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError
from gofile_tool.api.transport import decode_response
from gofile_tool.cli import engine
from gofile_tool.cli.extended_commands import read_targets
from gofile_tool.integrations.mcp import policy
from tests.support.http import Response, network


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


# --- engine error mapping -------------------------------------------------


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


# --- batch line length ---------------------------------------------------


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


# --- --value-file diagnostics ---------------------------------------------


def test_value_file_invalid_json_names_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(Gofile, "manage", Mock(return_value={"status": "ok"}))
    file = tmp_path / "value.json"
    file.write_text("{bad")
    envelope, code, _ = engine.run(["rename", "abc", "--value-file", str(file)])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--value-file" in envelope["error"]["message"]
    assert str(file) in envelope["error"]["message"]


# --- recursive upload destination ------------------------------------------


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


# --- MCP policy ------------------------------------------------------------


def test_journal_summary_missing_journal(tmp_path):
    with pytest.raises(GofileError) as error:
        policy.journal_summary(tmp_path)
    assert error.value.code == "NOT_FOUND"


def test_configured_root_accepts_dotdot_path(tmp_path):
    assert policy.configured_root(tmp_path / "x" / "..") == policy.configured_root(tmp_path)


# --- transport error wording -----------------------------------------------


def test_decode_response_unrecognized_status_is_not_labeled_non_json():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=200, payload={"status": "weird", "data": {}}))
    assert error.value.code == "API_ERROR"
    assert "unrecognized status" in str(error.value)
    assert "non-JSON" not in str(error.value)


def test_decode_response_non_json_body_still_labeled():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=200, payload=None))
    assert "non-JSON" in str(error.value)


# --- account minting retries -----------------------------------------------


def test_account_minting_uncertain_failure_is_not_replayed(monkeypatch, g):
    g.retries = 2
    g.token = None
    s = network(
        monkeypatch,
        g,
        [
            Response(status=500, payload={"status": "error"}),
            Response(payload={"status": "ok", "data": {"token": "fresh", "rootFolder": "r"}}),
        ],
    )
    pause = Mock()
    monkeypatch.setattr(g, "pause", pause)
    with pytest.raises(GofileError, match="may have been created") as error:
        g.new_account()
    assert error.value.retryable is False
    assert g.token is None
    assert s.request.call_count == 1
    pause.assert_not_called()


def test_post_mutation_still_never_replayed(monkeypatch, g):
    g.retries = 5
    s = network(monkeypatch, g, [Response(status=500, payload={"status": "error"})])
    with pytest.raises(GofileError):
        g.request("POST", "/contents/createFolder", json={})
    assert s.request.call_count == 1


def test_ambiguous_unauthorized_message_does_not_claim_entitlement_or_content_exists():
    with pytest.raises(GofileError) as error:
        decode_response(Response(status=401, payload={"status": "error-notPremium"}))
    assert error.value.code == "ACCESS_DENIED"
    assert "does not confirm whether the content ID exists" in str(error.value)
    assert "requires a different account tier" not in str(error.value)


# --- doctor reports instead of failing --------------------------------------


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


# --- --value / --value-file conflict ----------------------------------------


def test_value_and_value_file_conflict_rejected(tmp_path):
    file = tmp_path / "v.json"
    file.write_text('"x"')
    envelope, code, _ = engine.run(["rename", "abc", "--value", '"x"', "--value-file", str(file)])
    assert code == 2
    assert "not both" in envelope["error"]["message"]


# --- export-token force and dry-run warning ---------------------------------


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


# --- safe worker stderr diagnostics -------------------------------------------------


def test_supervisor_reports_worker_stderr_without_exposing_content(monkeypatch, capsys):
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", lambda *a, **kw: ("not json", "boom detail", 1))
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 6
    assert out["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert "boom detail" not in json.dumps(out)


def test_supervisor_deadline_reports_stderr_without_exposing_content(monkeypatch, capsys):
    import subprocess
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(
        supervisor.entry,
        "watch",
        Mock(side_effect=subprocess.TimeoutExpired("x", 1, stderr="partial log")),
    )
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 4
    assert out["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert "partial log" not in json.dumps(out)


def test_supervisor_quiet_on_success(monkeypatch, capsys):
    import sys

    from gofile_tool.cli import supervisor

    monkeypatch.setattr(sys, "argv", ["gft", "i", "abc", "--json"])
    envelope = {
        "schema_version": "1",
        "ok": True,
        "command": "info",
        "data": {},
        "error": None,
        "warnings": [],
    }
    monkeypatch.setattr(
        supervisor.entry, "watch", lambda *a, **kw: (json.dumps(envelope), "noise", 0)
    )
    with pytest.raises(SystemExit) as e:
        supervisor.entrypoint()
    out = json.loads(capsys.readouterr().out)
    assert e.value.code == 0 and out["warnings"] == []


def test_stderr_tail_bytes_and_bounds():
    from gofile_tool.cli.supervisor import stderr_tail

    assert stderr_tail(None) == ""
    assert stderr_tail(b"abc\n") == "abc"
    assert stderr_tail("x" * 600) == "x" * 500


@pytest.mark.parametrize("timeout", [False, True])
def test_supervisor_never_surfaces_untrusted_stderr(monkeypatch, capsys, timeout):
    import secrets
    import subprocess
    import sys

    from gofile_tool.cli import supervisor

    # Generated test values, not credentials; the child may log a token the
    # supervisor has never seen, so argv-only redaction is insufficient.
    fixture_secret = secrets.token_urlsafe(32)
    fixture_stderr = "worker output contains " + fixture_secret
    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    if timeout:
        fake_watch = Mock(side_effect=subprocess.TimeoutExpired("x", 1, stderr=fixture_stderr))
    else:
        fake_watch = Mock(return_value=("not json", fixture_stderr, 1))
    monkeypatch.setattr(supervisor.entry, "watch", fake_watch)
    with pytest.raises(SystemExit) as exc:
        supervisor.entrypoint()
    result = capsys.readouterr()
    output = json.loads(result.out)
    assert exc.value.code == (4 if timeout else 6)
    assert output["warnings"]
    assert fixture_secret not in result.out
    assert fixture_secret not in result.err


def test_supervisor_withholds_stderr_from_real_child(monkeypatch, capsys):
    import secrets
    import sys

    from gofile_tool.cli import supervisor

    fixture_secret = secrets.token_urlsafe(32)
    watch = supervisor.watch

    def run_child(_command, _input, deadline, *, env=None):
        program = "import sys; sys.stderr.write(sys.stdin.read()); sys.exit(1)"
        return watch([sys.executable, "-c", program], fixture_secret, deadline, env=env)

    monkeypatch.setattr(sys, "argv", ["gft", "doctor", "--json"])
    monkeypatch.setattr(supervisor.entry, "watch", run_child)
    with pytest.raises(SystemExit) as exc:
        supervisor.entrypoint()
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert exc.value.code == 6
    assert data["error"]["code"] == "WORKER_ERROR"
    assert data["warnings"] == ["Worker stderr omitted to prevent sensitive data exposure"]
    assert fixture_secret not in out.out and fixture_secret not in out.err
