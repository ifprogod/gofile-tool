"""End-to-end CLIENT tests against simulated service accounts and API gates."""

import json
from unittest.mock import Mock

import pytest

from gofile_tool import Gofile
from gofile_tool.cli.engine import run
from gofile_tool.errors import GofileError
from tests.fixtures.proxy import http_proxy, socks_proxy


@pytest.mark.parametrize(
    "code,error",
    [
        ("private", "ACCESS_DENIED"),
        ("password", "PASSWORD_REQUIRED"),
        ("expired", "CONTENT_EXPIRED"),
        ("missing", "NOT_FOUND"),
        ("malformed", "SCHEMA_ERROR"),
    ],
)
def test_simulated_access_gates(fake_service, code, error):
    g = Gofile(token="guest-test-token", auth_mode="api", retries=0)
    with pytest.raises(GofileError) as e:
        g.info(code)
    assert e.value.code == error


def test_simulated_password(fake_service):
    g = Gofile(token="guest-test-token", auth_mode="api")
    assert g.info("password", password="correct password")["data"]["canAccess"]
    calls = fake_service[1]["calls"]
    assert "correct password" not in calls[-1][1]


def test_simulated_premium_not_real_entitlement(fake_service):
    with pytest.raises(GofileError) as e:
        Gofile(token="guest-test-token", auth_mode="api").info("premium")
    assert e.value.code == "PREMIUM_REQUIRED"
    assert Gofile(token="premium-test-token", auth_mode="api").info("premium")["status"] == "ok"


def test_simulated_401_notpremium_does_not_claim_tier_or_content_existence(fake_service):
    with pytest.raises(GofileError) as error:
        Gofile(token="guest-test-token", auth_mode="api").info("not-premium-401")
    assert error.value.code == "ACCESS_DENIED"
    assert "does not confirm whether the content ID exists" in str(error.value)
    assert error.value.api_status == "error-notPremium"


def test_simulated_signature(fake_service):
    provider = Mock()
    provider.get.return_value = "fixture-signature"
    assert Gofile(token="guest-test-token", provider=provider).info("signature")["status"] == "ok"
    provider.get.assert_called_once()


def test_simulated_frozen_not_downloaded(fake_service, tmp_path):
    g = Gofile(token="guest-test-token", auth_mode="api")
    result = g.download("frozen", tmp_path)
    assert result[0]["error"]["code"] == "CONTENT_FROZEN"
    assert not any("/store/" in call[1] for call in fake_service[1]["calls"])


def test_simulated_pagination_over_200(fake_service):
    files = Gofile(token="guest-test-token", auth_mode="api").walk("root")
    assert len(files) == 205 and len({f["id"] for f in files}) == 205
    assert len(fake_service[1]["calls"]) == 3


def test_simulated_rate_limit(fake_service, monkeypatch):
    g = Gofile(token="guest-test-token", auth_mode="api", retries=2)
    monkeypatch.setattr(g, "pause", lambda *a, **k: None)
    assert g.info("retry")["status"] == "ok"
    assert fake_service[1]["failures"]["retry"] == 3


@pytest.mark.parametrize("factory", [http_proxy, socks_proxy], ids=["http", "socks5h"])
def test_real_proxy_wire_all_operations(fake_service, factory, tmp_path):
    with factory() as (proxy, calls):
        with Gofile(proxy=proxy, auth_mode="api") as g:
            g.new_account()
            g.info("fixture")
            assert g.download("fixture", tmp_path)[0]["ok"]
            f = tmp_path / "upload.txt"
            f.write_text("proxy roundtrip")
            result = g.upload(f)
            fid = result["file_id"]
            g.set_public(fid)
            g.delete(fid)
        assert len(fake_service[1]["calls"]) >= 7
        assert fake_service[1]["uploads"] == [fid] and fake_service[1]["deleted"] == [fid]
        # HTTP proxy counts per-request forwards; SOCKS5 counts keep-alive TCP tunnels.
        if proxy.startswith("http"):
            assert len(calls) == len(fake_service[1]["calls"])
        else:
            assert 1 <= len(calls) <= len(fake_service[1]["calls"])


def test_dead_proxy_never_falls_back(fake_service):
    g = Gofile(
        token="guest-test-token",
        auth_mode="api",
        proxy="http://127.0.0.1:1",
        timeout=0.2,
        retries=0,
    )
    with pytest.raises(GofileError):
        g.info("fixture")
    assert fake_service[1]["calls"] == []


@pytest.mark.parametrize("command", ["info", "i", "ls", "download", "dl", "doctor"])
def test_cli_read_commands_simulated(fake_service, tmp_path, command, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "guest-test-token")
    argv = [command, "fixture", "--auth-mode", "api"]
    if command in ("download", "dl", "doctor"):
        # Only these commands read -o; `info` rejects options it never uses.
        argv += ["-o", str(tmp_path)]
    envelope, code, _ = run(argv)
    assert code == 0 and envelope["ok"]


@pytest.mark.parametrize("command", ["upload", "up"])
def test_cli_upload_simulated(fake_service, tmp_path, command):
    path = tmp_path / "fixture.txt"
    path.write_text("cli upload fixture")
    tokenfile = tmp_path / "owner.token"
    envelope, code, _ = run(
        [command, str(path), "--auth-mode", "api", "--public", "--export-token", str(tokenfile)]
    )
    assert code == 0 and envelope["ok"] and envelope["data"]["public"]
    assert tokenfile.read_text().strip() == "guest-test-token"
    assert "guest-test-token" not in json.dumps(envelope)


@pytest.mark.parametrize("command", ["delete", "rm", "public"])
def test_cli_owner_mutations_simulated(fake_service, command, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "owner-test-token")
    envelope, code, _ = run([command, "owned", "--auth-mode", "api", "--yes"])
    assert code == 0 and envelope["ok"]


def test_cli_delete_requires_explicit_confirmation(fake_service, monkeypatch):
    monkeypatch.setenv("GOFILE_TOKEN", "owner-test-token")
    envelope, code, _ = run(["rm", "owned"])
    assert code == 2 and not envelope["ok"]
    assert not fake_service[1]["calls"]


def test_timeout_simulated(fake_service):
    g = Gofile(token="guest-test-token", auth_mode="api", timeout=0.05, retries=0)
    with pytest.raises(GofileError) as e:
        g.info("slow")
    assert e.value.code == "NETWORK_ERROR"


def test_guest_force_export_replaces_existing_only_when_account_is_minted(fake_service, tmp_path):
    source = tmp_path / "fixture.txt"
    source.write_text("generated-fixture")
    tokenfile = tmp_path / "fixture.token"
    tokenfile.write_text("old-test-token\n")
    envelope, code, _ = run(
        [
            "upload",
            str(source),
            "--auth-mode",
            "api",
            "--export-token",
            str(tokenfile),
            "--force",
        ]
    )
    assert code == 0 and envelope["ok"]
    assert tokenfile.read_text() == "guest-test-token\n"
    assert "guest-test-token" not in json.dumps(envelope)
