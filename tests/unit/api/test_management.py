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
    if action in {"account", "reset-token"}:
        request.side_effect = [
            {"status": "ok", "data": {"id": "8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e"}},
            request.return_value,
        ]
    monkeypatch.setattr(client, "request", request)
    value = (
        {"expireTime": 123}
        if action in ("direct-link", "update-link")
        else "tester@example.com"
        if action == "register"
        else "new-name"
    )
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
    elif action == "reset-token":
        # Two-step flow: resolve the account id, then POST the real resettoken route.
        assert request.call_args_list[0].args == ("GET", "/accounts/getid")
        assert request.call_args.args == (
            "POST",
            "/accounts/8b9c0d1e-2f3a-4b4c-ad5e-6f7a8b9c0d1e/resettoken",
        )
        assert request.call_args.kwargs["json"] == {}
    else:
        assert request.call_args.args == (method, path.format(target="source", link_id="link"))
    assert request.call_args.kwargs["auth"] == (action not in {"servers", "register"})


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


@pytest.mark.parametrize(
    ("action", "kwargs"),
    [
        ("mkdir", {"target": "parent"}),
        ("rename", {"target": "abc"}),
    ],
)
def test_name_value_requires_a_json_string(action, kwargs):
    """A non-string name must be an input-shape error with an example, not UNSAFE_PATH."""
    with pytest.raises(GofileError) as error:
        Gofile(token="test-owner").manage(action=action, value={"name": "x"}, **kwargs)
    assert error.value.code == "INVALID_INPUT"
    assert "JSON string" in str(error.value)
    assert "Example" in str(error.value)


def test_register_uses_the_public_unauthed_account_endpoint_and_redacts_tokens(monkeypatch):
    client = Gofile()
    request = Mock(
        return_value={"status": "ok", "data": {"token": "private", "email": "a@example.com"}}
    )
    monkeypatch.setattr(client, "request", request)
    result = client.create_account("a@example.com")
    request.assert_called_once_with(
        "POST", "/accounts", auth=False, json={"email": "a@example.com"}
    )
    assert result == {"status": "ok", "data": {"email": "a@example.com"}}


def test_register_rejects_bad_email_before_request(monkeypatch):
    client = Gofile()
    request = Mock()
    monkeypatch.setattr(client, "request", request)
    for value in ("", "missing-at.example", "a @example.com", "a" * 255 + "@example.com"):
        with pytest.raises(GofileError) as error:
            client.manage("register", value=value)
        assert error.value.code == "INVALID_INPUT"
    request.assert_not_called()


def test_expiry_can_opt_into_delete_after_expiry(monkeypatch):
    client = Gofile(token="owner")
    request = Mock(return_value={"status": "ok", "data": {}})
    monkeypatch.setattr(client, "request", request)
    client.set_attribute("folder", "expiry", 1_800_000_000, delete_after_expiry=True)
    assert request.call_args.args == ("PUT", "/contents/folder/update")
    assert request.call_args.kwargs["json"] == {
        "attribute": "expiry",
        "attributeValue": 1_800_000_000,
        "recursive": False,
        "deleteAfterExpiry": True,
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "action": "set",
            "target": "x",
            "attribute": "tags",
            "value": "tag",
            "delete_after_expiry": True,
        },
        {
            "action": "set",
            "target": "x",
            "attribute": "expiry",
            "value": 1,
            "delete_after_expiry": 1,
        },
        {
            "action": "copy",
            "target": "x",
            "destination": "dest",
            "delete_after_expiry": True,
        },
    ],
)
def test_delete_after_expiry_is_expiry_only_and_strict_boolean(kwargs):
    with pytest.raises(GofileError) as error:
        Gofile(token="owner").manage(**kwargs)
    assert error.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "data,ok",
    [
        ({}, True),
        ({"abc": {"status": "ok"}}, True),
        ({"abc": {"status": "error-owner"}}, False),
        ({"other": {"status": "ok"}}, False),
    ],
)
def test_delete_accepts_documented_empty_success_or_complete_per_id_results(monkeypatch, data, ok):
    client = Gofile(token="owner")
    monkeypatch.setattr(client, "request", Mock(return_value={"status": "ok", "data": data}))
    if ok:
        assert client.delete("abc")["status"] == "ok"
    else:
        with pytest.raises(GofileError) as error:
            client.delete("abc")
        assert error.value.code == "PARTIAL_FAILURE"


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
    files = [
        {"name": "a.txt", "size": 1},
        {"name": "b.jpg", "size": 3},
        {"name": "c.txt", "size": 9},
    ]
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


@pytest.mark.parametrize("cmd", ["empty-recycle", "delete-link", "reset-token"])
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
    assert run(["reset-token", "--yes"])[1] == 0
    assert manage.call_args.args[0] == "reset-token"
    assert run(["register", "--email", "new@example.com"])[1] == 0
    assert manage.call_args.args[0] == "register"
    assert manage.call_args.kwargs["value"] == "new@example.com"
    assert (
        run(
            [
                "set",
                "folder",
                "--attribute",
                "expiry",
                "--value",
                "1800000000",
                "--delete-after-expiry",
                "--yes",
            ]
        )[1]
        == 0
    )
    assert manage.call_args.kwargs["delete_after_expiry"] is True


def test_register_requires_email_and_rejects_target_or_token_export(tmp_path):
    assert run(["register"])[1] == 2
    assert run(["register", "unexpected", "--email", "a@example.com"])[1] == 2
    token_file = tmp_path / "token"
    assert run(["register", "--email", "a@example.com", "--export-token", str(token_file)])[1] == 2
    assert not token_file.exists()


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
