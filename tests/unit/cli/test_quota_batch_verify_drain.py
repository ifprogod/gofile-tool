"""CLI: quota, SDK v2 batch from stdin, verify, and queue drain."""

import hashlib
import io
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from gofile_tool import Gofile
from gofile_tool.api.quota import compute_quota
from gofile_tool.cli.engine import run as cli_run
from gofile_tool.jobs.download_queue import DownloadQueue


def test_quota_sdk_v2_batch_stdin_verify_and_queue_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Gofile(token="owner-tok", auth_mode="api") as client:
        client.manage = MagicMock(  # type: ignore[method-assign]
            return_value={
                "status": "ok",
                "data": {
                    "id": "acc1",
                    "tier": "standard",
                    "rootFolder": "root1",
                    "statsCurrent": {"storage": 1024, "fileCount": 2, "folderCount": 1},
                    "ipTraffic": {
                        "2026": {"12": {"2": 5_000_000_000}, "11": {"20": 15_000_000_000}}
                    },
                },
            }
        )
        q = compute_quota(client, today=date(2026, 12, 2))
        assert q["ip_traffic_today_bytes"] == 5_000_000_000
        assert q["ip_traffic_30d_bytes"] == 20_000_000_000
        assert q["free_tier_reference_used_pct"] == 20.0

        # Delete accepts an iterable as well as varargs
        client.request = MagicMock(  # type: ignore[method-assign]
            return_value={
                "status": "ok",
                "data": {"id-one": {"status": "ok"}, "id-two": {"status": "ok"}},
            }
        )
        client.delete(["id-one", "id-two"])
        assert client.request.call_args.kwargs["json"]["contentsId"] == "id-one,id-two"

        # SDK v2 helpers delegate to `request`
        client.mkdir("parent1", "sub")
        client.rename("item1", "renamed")
        client.set_attribute("item1", "description", "notes")
        client.copy("item1", "dest1")
        client.move("item1", "dest1")
        client.import_content("shared1")
        client.search("root1", "invoice")
        client.create_direct_link("item1")
        client.update_direct_link("item1", "lnk1", {"expireTime": 0})
        client.delete_direct_link("item1", "lnk1")

    # A bare digest calculation is supported; an expected value adds a tri-state comparison.
    f = tmp_path / "sample.bin"
    f.write_bytes(b"hello")
    sha = hashlib.sha256(b"hello").hexdigest()
    e1, c1, _ = cli_run(["verify", str(f), "--json"])
    assert c1 == 0 and e1["data"]["matched"] is None
    e2, c2, _ = cli_run(["verify", str(f), "--sha256", sha, "--json"])
    assert c2 == 0 and e2["data"]["matched"] is True
    e3, c3, _ = cli_run(["verify", str(f), "--sha256", "not-a-digest", "--json"])
    assert c3 == 5 and e3["error"]["code"] == "INTEGRITY_ERROR"

    # Batch `-` stdin support
    monkeypatch.setattr("sys.stdin", io.StringIO("codeA\ncodeB\n"))
    from gofile_tool.cli.extended_commands import read_targets

    assert read_targets("-") == ["codeA", "codeB"]

    # DownloadQueue.drain
    qdir = tmp_path / "qdrain"
    dq = DownloadQueue(qdir)
    dq.add("code1", str(tmp_path / "o1"))
    dq.add("code2", str(tmp_path / "o2"))
    runner = Gofile(token="owner-tok", auth_mode="api")
    runner.download = lambda *a, **kw: [{"ok": True}]  # type: ignore[method-assign]
    summary = dq.drain(runner)
    assert summary["total"] == 2 and summary["completed"] == 2 and summary["failed"] == 0


def test_verify_rejects_explicitly_empty_sha256(tmp_path):
    """F111: `--sha256 ""` is an explicit check request and must fail closed, not skip."""
    target = tmp_path / "empty-digest.bin"
    target.write_bytes(b"payload")
    envelope, code, _ = cli_run(["verify", str(target), "--sha256", "", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_quota_premium_reports_credit_and_omits_free_reference() -> None:
    """Premium pay-as-you-go: credit balance/rates replace the free-tier reference."""
    with Gofile(token="premium-tok", auth_mode="api") as client:
        client.manage = MagicMock(  # type: ignore[method-assign]
            return_value={
                "status": "ok",
                "data": {
                    "id": "prem1",
                    "tier": "premium",
                    "premiumType": "credit",
                    "rootFolder": "rootp",
                    "credit": 1.94,
                    "currency": "USD",
                    "creditMinMonthlyPrice": 10,
                    "creditStorageRate": 3,
                    "creditTrafficRate": 2,
                    "statsCurrent": {"storage": 43_181_797, "fileCount": 3, "folderCount": 8},
                    "ipTraffic": {"2026": {"12": {"23": 1_000}}},
                },
            }
        )
        q = compute_quota(client, today=date(2026, 12, 23))
    assert q["tier"] == "premium"
    assert q["credit"] == 1.94
    assert q["credit_currency"] == "USD"
    assert q["premium_type"] == "credit"
    assert q["credit_min_monthly_price"] == 10
    assert q["credit_storage_rate_per_tb_month"] == 3
    assert q["credit_traffic_rate_per_tb"] == 2
    assert q["free_tier_reference_cap_bytes"] is None
    assert q["free_tier_reference_used_pct"] is None


def test_account_emits_free_tier_warning_and_stays_quiet_for_premium(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_file = tmp_path / "account.token"
    token_file.write_text("tok-value\n", encoding="utf-8")
    token_file.chmod(0o600)
    state = {
        "payload": {
            "status": "ok",
            "data": {"id": "g1", "tier": "guest", "rootFolder": "r1"},
        }
    }

    def fake_manage(self: object, action: str, *args: object, **kwargs: object) -> dict:
        assert action == "account"
        return dict(state["payload"])

    monkeypatch.setattr(Gofile, "manage", fake_manage)

    envelope, code, _ = cli_run(["account", "--token-file", str(token_file), "--json"])
    assert code == 0
    assert any("guest tier" in w for w in envelope["warnings"])
    assert any("free-tier limits" in w for w in envelope["warnings"])

    state["payload"] = {
        "status": "ok",
        "data": {"id": "p1", "tier": "premium", "rootFolder": "r2"},
    }
    envelope2, code2, _ = cli_run(["account", "--token-file", str(token_file), "--json"])
    assert code2 == 0
    assert not any("free-tier limits" in w for w in envelope2["warnings"])


def test_record_tier_warnings_handles_edge_shapes() -> None:
    """Every branch of the account tier warning helper: non-dict, missing tier, tiers."""
    from gofile_tool.cli.commands import _record_tier_warnings

    env: dict = {}
    _record_tier_warnings(None, env)  # non-dict result
    _record_tier_warnings({"status": "ok", "data": None}, env)  # no account payload
    _record_tier_warnings({"status": "ok", "data": {"rootFolder": "r"}}, env)  # tier missing
    assert env.get("warnings") is None or env == {}

    _record_tier_warnings({"status": "ok", "data": {"tier": "standard"}}, env)
    assert any(w.startswith("standard tier: ") for w in env["warnings"])

    env2: dict = {}
    _record_tier_warnings({"status": "ok", "data": {"tier": "premium"}}, env2)
    assert env2 == {}
