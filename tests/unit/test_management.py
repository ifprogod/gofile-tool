"""Contract-level tests for the independently implemented management adapters."""

import json
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.api.management import OPERATIONS, redact
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from gofile_tool.transfers.planning import select_files


@pytest.mark.parametrize("action", OPERATIONS)
def test_management_request_contract(action, monkeypatch):
    client = Gofile(token="test-owner")
    request = Mock(
        return_value={
            "status": "ok",
            "data": {"token": "secret", "items": [{"name": "file", "password": "secret"}]},
        }
    )
    if action == "account":
        request.side_effect = [
            {"status": "ok", "data": {"id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"}},
            request.return_value,
        ]
    monkeypatch.setattr(client, "request", request)
    value = {"expireTime": 123} if action in ("direct-link", "update-link") else "new-name"
    result = client.manage(
        action,
        "source",
        destination="destination",
        value=value,
        attribute="description",
        link_id="link",
        query="search",
    )
    assert "secret" not in json.dumps(result)
    method, path, required = OPERATIONS[action]
    if action == "account":
        assert request.call_args_list[0].args == (method, path)
        assert request.call_args.args == ("GET", "/accounts/8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e")
    else:
        assert request.call_args.args == (method, path.format(target="source", link_id="link"))
    assert request.call_args.kwargs["auth"] == (action != "servers")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"action": "unknown"},
        {"action": "mkdir", "target": "abc"},
        {"action": "set", "target": "abc", "attribute": "unknown", "value": 1},
        {"action": "direct-link", "target": "abc", "value": 3},
    ],
)
def test_management_rejects_invalid_arguments(kwargs):
    with pytest.raises(GofileError):
        Gofile(token="test-owner").manage(**kwargs)


def test_owner_required_and_anonymous_servers(monkeypatch):
    client = Gofile()
    client.token = None
    with pytest.raises(GofileError):
        client.manage("account")
    request = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(client, "request", request)
    client.manage("servers")
    assert request.call_args.kwargs["auth"] is False


def test_selection_rules():
    files = [dict(name="a.txt", size=1), dict(name="b.jpg", size=3), dict(name="c.txt", size=9)]
    assert len(select_files(files)) == 3
    assert select_files(files, include="*.txt", exclude="c*") == files[:1]
    assert select_files(files, min_size=2, max_size=5) == files[1:2]
    with pytest.raises(GofileError):
        select_files(files, max_files=2)
    with pytest.raises(GofileError):
        select_files(files, min_size=-1)
    with pytest.raises(GofileError):
        select_files(files, min_size=10, max_size=1)
    with pytest.raises(GofileError):
        select_files(files, max_files=0)


def test_plan_does_not_create_output(monkeypatch, tmp_path):
    client = Gofile()
    monkeypatch.setattr(client, "walk", lambda *a, **kw: [{"name": "a", "id": "a", "size": 1}])
    output = tmp_path / "absent"
    assert client.download("a", output, dry_run=True)[0]["planned"]
    assert not output.exists()
    with pytest.raises(GofileError):
        client.download("a", output, workers=0)


@pytest.mark.parametrize("cmd", ["tree", "links"])
def test_tree_links(cmd, fake_service):
    envelope, code, _ = run([cmd, "fixture", "--auth-mode", "api"])
    assert code == 0 and envelope["ok"]


@pytest.mark.parametrize("expected", [None, "bad"])
def test_local_verify(tmp_path, expected):
    f = tmp_path / "file"
    f.write_bytes(b"abc")
    args = ["verify", str(f)] + (["--sha256", expected] if expected else [])
    envelope, code, _ = run(args)
    assert code == (5 if expected else 0)
    if not expected:
        assert envelope["data"]["sha256"].startswith("ba7816")


def test_batch_with_success_failure_and_comments(fake_service, tmp_path):
    f = tmp_path / "targets.txt"
    f.write_text("# comment\n\nfixture\nmissing\nfixture\n")
    result, code, _ = run(["batch", str(f), "-o", str(tmp_path / "files"), "--auth-mode", "api"])
    assert code == 5 and len(result["data"]["jobs"]) == 2
    assert result["data"]["failed"] == 1


@pytest.mark.parametrize("text", ["", "\n".join(["fixture"] * 1_000_001)])
def test_batch_input_limits(tmp_path, text):
    f = tmp_path / "targets"
    f.write_text(text)
    assert run(["batch", str(f)])[1] == 2


def test_batch_success(fake_service, tmp_path):
    f = tmp_path / "targets"
    f.write_text("fixture")
    assert run(["batch", str(f), "-o", str(tmp_path / "files"), "--auth-mode", "api"])[1] == 0


@pytest.mark.parametrize("cmd", ["empty-recycle", "delete-link"])
def test_destructive_management_confirmation(cmd):
    args = [cmd] + (["abc", "--link-id", "link"] if cmd == "delete-link" else [])
    assert run(args)[1] == 2


def test_cli_management_and_value_file(monkeypatch, tmp_path):
    manage = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(Gofile, "manage", manage)
    f = tmp_path / "value.json"
    f.write_text('"changed"')
    assert run(["rename", "abc", "--value-file", str(f)])[1] == 0
    assert manage.call_args.kwargs["value"] == "changed"
    assert run(["mkdir", "parent", "--value", '"child"'])[1] == 0
    assert manage.call_args.kwargs["value"] == "child"
    assert run(["empty-recycle", "--yes"])[1] == 0


def test_schema_and_redaction():
    assert run(["schema"])[0]["data"]["title"] == "GFT CLI response v1"
    assert redact({"a": [1, None, {"Cookie": "x"}]}) == {"a": [1, None, {}]}


@pytest.mark.parametrize("size", [None, "3", -1, True])
def test_selection_bad_size_metadata(size):
    with pytest.raises(GofileError) as error:
        select_files([{"name": "file", "size": size}])
    assert error.value.code == "SCHEMA_ERROR"


def test_batch_rejects_long_line(tmp_path):
    file = tmp_path / "targets"
    file.write_text("a" * 2049)
    assert run(["batch", str(file)])[1] == 2


@pytest.mark.parametrize(
    "data,failed",
    [
        ({"item": {"status": "error-notOwner"}}, True),
        ({"item": {"status": "ok"}}, False),
        ([], False),
    ],
)
def test_management_nested_outcomes(monkeypatch, data, failed):
    client = Gofile(token="owner")
    monkeypatch.setattr(client, "request", lambda *a, **kw: {"status": "ok", "data": data})
    if failed:
        with pytest.raises(GofileError) as error:
            client.manage("restore", "file")
        assert error.value.code == "PARTIAL_FAILURE"
    else:
        assert client.manage("restore", "file")["status"] == "ok"


def test_selection_preserves_original_metadata_objects_from_generator():
    metadata = {"name": "note.txt", "_parts": ("folder",), "size": 4, "other": {"id": "x"}}
    selected = select_files((value for value in [metadata]), include="folder/*.txt")
    assert len(selected) == 1
    assert selected[0] is metadata
    assert selected[0]["other"] == {"id": "x"}


def test_direct_link_auth_arrays_are_redacted_without_removing_url(monkeypatch):
    client = Gofile(token="test-owner")
    response = {
        "status": "ok",
        "data": {
            "directLink": "https://store.gofile.io/download/direct/example",
            "auth": ["alice:synthetic-secret"],
            "nested": [{"Auth": ["bob:synthetic-secret"]}],
        },
    }
    monkeypatch.setattr(client, "request", Mock(return_value=response))
    result = client.manage("direct-link", "source", value={})
    assert "synthetic-secret" not in json.dumps(result)
    assert result["data"]["directLink"] == response["data"]["directLink"]
    assert response["data"]["auth"] == ["alice:synthetic-secret"]
