"""`gft.policy.toml` guardrails: discovery, deny, dry-run-only, overwrite, bytes, bypass."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gofile_tool.cli import commands, output
from gofile_tool.cli.engine import run as engine_run
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError
from gofile_tool.policy import (
    assert_bytes_planned,
    enforce_policy,
    load_policy,
    planned_bytes_cap,
)


def _write_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    config = tmp_path / "xdg" / "gofile-tool"
    config.mkdir(parents=True, exist_ok=True)
    path = config / "gft.policy.toml"
    path.write_text(body, encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("GFT_POLICY_BYPASS", raising=False)
    return path


def test_missing_policy_file_allows_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty"))
    monkeypatch.chdir(tmp_path)
    assert load_policy() is None
    args = build_parser().parse_args(["delete", "ABC", "--yes"])
    enforce_policy(args)  # must not raise


def test_deny_refuses_the_command_with_policy_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, 'deny = ["delete", "empty-recycle"]\n')
    envelope, code, _ = engine_run(["delete", "ABC", "--yes", "--json"])
    assert code == 3
    assert envelope["error"]["code"] == "POLICY_DENIED"
    assert "denied by" in envelope["error"]["message"]
    assert "GFT_POLICY_BYPASS" in envelope["error"]["suggestion"]


def test_require_dry_run_first_allows_only_dry_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "plan.bin"
    source.write_bytes(b"plan me")
    _write_policy(tmp_path, monkeypatch, 'require_dry_run_first = ["upload"]\n')
    # The real run is refused before any credential or network work...
    envelope, code, _ = engine_run(["upload", str(source), "--json"])
    assert code == 3
    assert envelope["error"]["code"] == "POLICY_DENIED"
    # ...while the planning form completes offline.
    monkeypatch.setenv("GOFILE_TOKEN", "dummy-token-for-policy-test")
    envelope, code, _ = engine_run(["upload", str(source), "--dry-run", "--json"])
    assert code == 0, envelope
    assert envelope["data"]["total"] == 1


def test_allow_overwrite_false_refuses_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "allow_overwrite = false\n")
    args = build_parser().parse_args(["keygen", "--audit", "--force", "--json"])
    with pytest.raises(GofileError, match="allow_overwrite"):
        enforce_policy(args)
    args = build_parser().parse_args(["keygen", "--audit", "--json"])
    enforce_policy(args)  # without --force the command is untouched


def test_bypass_is_audited_in_the_control_plane_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, 'deny = ["delete"]\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")
    envelope, code, _ = engine_run(["delete", "ABC", "--yes", "--json"])
    # The policy no longer refuses; the run proceeds to authentication instead.
    assert envelope["error"]["code"] != "POLICY_DENIED"
    audit = tmp_path / ".gft-controlplane-audit.jsonl"
    records = [json.loads(line) for line in audit.read_text().splitlines() if line]
    assert any(
        r["action"] == "policy_bypass" and r["details"]["command"] == "delete" for r in records
    )


def test_bypass_without_policy_writes_no_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")
    envelope, code, _ = engine_run(["doctor", "--local", "--json"])
    assert code == 0
    assert not (tmp_path / ".gft-controlplane-audit.jsonl").exists()


def test_unknown_key_and_malformed_file_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "denyy = []\n")
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 2
    assert "unknown key" in envelope["error"]["message"]

    _write_policy(tmp_path, monkeypatch, "deny = [unclosed\n")
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 2
    assert "malformed" in envelope["error"]["message"]


def test_explicit_policy_flag_overrides_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty"))
    monkeypatch.chdir(tmp_path)
    custom = tmp_path / "custom.toml"
    custom.write_text('deny = ["cache"]\n', encoding="utf-8")
    envelope, code, _ = engine_run(["cache", "stats", "--json", "--policy", str(custom)])
    assert code == 3
    assert envelope["error"]["code"] == "POLICY_DENIED"
    missing = tmp_path / "nope.toml"
    envelope, code, _ = engine_run(["cache", "stats", "--json", "--policy", str(missing)])
    assert code == 2
    assert "not found" in envelope["error"]["message"]


def test_max_bytes_cap_helpers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 1000\n")
    assert planned_bytes_cap(None) == 1000
    assert_bytes_planned(1000, None)  # at the cap is fine
    with pytest.raises(GofileError, match="max_bytes_per_run"):
        assert_bytes_planned(1001, None)
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")
    assert planned_bytes_cap(None) is None
    assert_bytes_planned(10**9, None)


def test_upload_enforces_bytes_before_touching_the_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 10\n")
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 100)

    class ExplodingClient:
        def upload(self, *args: object, **kwargs: object) -> object:
            raise AssertionError("upload must not run past the policy cap")

    args = build_parser().parse_args(["upload", str(source), "--json"])
    envelope = output.empty_envelope()
    with pytest.raises(GofileError, match="max_bytes_per_run"):
        commands.execute(ExplodingClient(), args, None, envelope)  # type: ignore[arg-type]


def test_download_enforces_bytes_before_transferring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.repo_client import DirectUnpackClient

    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 10\n")
    payload = tmp_path / "dl.bin"
    payload.write_bytes(b"y" * 100)
    client = DirectUnpackClient()
    client.retries = 0
    client.upload(payload, folder_id="root1")
    with pytest.raises(GofileError, match="max_bytes_per_run"):
        client.download("root1", tmp_path / "out", policy_file=None)


def test_load_policy_rejects_bad_field_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = -5\n")
    with pytest.raises(GofileError, match="positive"):
        load_policy()
    _write_policy(tmp_path, monkeypatch, 'deny = "delete"\n')
    with pytest.raises(GofileError, match="list of names"):
        load_policy()
    _write_policy(tmp_path, monkeypatch, 'allow_overwrite = "yes"\n')
    with pytest.raises(GofileError, match="true or false"):
        load_policy()


def test_toml_loader_requires_tomllib_or_tomli(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    from gofile_tool.policy import _load_toml

    real_import = builtins.__import__

    def blocked(name: str, *args: object, **kwargs: object) -> object:
        if name in ("tomllib", "tomli"):
            raise ModuleNotFoundError(name)
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(GofileError, match="Python 3.11"):
        _load_toml("deny = []")


def test_bypass_survives_an_unwritable_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(tmp_path, monkeypatch, 'deny = ["delete"]\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")

    from gofile_tool import policy as policy_module
    from gofile_tool.controlplane import audit as audit_module

    def broken_append(self: object, *args: object, **kwargs: object) -> object:
        raise OSError("audit disk full")

    monkeypatch.setattr(audit_module.AuditLog, "append", broken_append)
    # The bypass must not fail even when the audit log cannot be written.
    args = build_parser().parse_args(["delete", "ABC", "--yes"])
    policy_module.enforce_policy(args)


def test_unknown_command_names_in_policy_lists_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mistyped deny entry must be rejected, not silently never enforced."""
    _write_policy(tmp_path, monkeypatch, 'deny = ["delte"]\n')
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 2
    assert "unknown command" in envelope["error"]["message"]
    assert "delte" in envelope["error"]["message"]

    _write_policy(tmp_path, monkeypatch, 'require_dry_run_first = ["uplod"]\n')
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 2
    assert "uplod" in envelope["error"]["message"]


def test_policy_lists_accept_core_extended_and_alias_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_policy(
        tmp_path,
        monkeypatch,
        'deny = ["delete", "empty-recycle", "up", "doctor"]\n'
        'require_dry_run_first = ["upload", "sync"]\n',
    )
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 0 and envelope["ok"]


def test_byte_cap_covers_sync_pack_archive_and_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`max_bytes_per_run` must apply to every transfer path, not only `upload`.

    The plain upload path checked the cap; sync push, pack-upload,
    archive-upload and stream-upload reached the wire without ever consulting
    the policy.
    """
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 4096)
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 100\n")

    commands = [
        ["sync", str(source), "--folder-id", "dest"],
        ["pack-upload", str(source), "--folder-id", "dest"],
        ["archive-upload", str(source), "--folder-id", "dest"],
        ["stream-upload", str(source), "--name", "big.bin", "--folder-id", "dest"],
    ]
    for argv in commands:
        envelope, code, _ = engine_run([*argv, "--json"])
        assert code == 3, argv
        assert envelope["error"]["code"] == "POLICY_DENIED", argv

    # stdin streams cannot be measured at all: fail closed under a cap.
    envelope, code, _ = engine_run(
        ["stream-upload", "-", "--name", "piped.bin", "--folder-id", "dest", "--json"]
    )
    assert code == 3
    assert envelope["error"]["code"] == "POLICY_DENIED"
    assert "stdin" in envelope["error"]["message"]


def test_byte_cap_allows_small_transfers_and_no_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "small.bin"
    source.write_bytes(b"tiny")
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 100000\n")
    # Under the cap the preflight passes; the run then needs a real service, so
    # only assert that the policy layer does not deny it.
    from gofile_tool.policy import assert_path_bytes_planned

    assert_path_bytes_planned(str(source), None)  # no policy file → no scan, no error
    envelope, code, _ = engine_run(["cache", "stats", "--json"])
    assert code == 0 and envelope["ok"]


def test_sync_dry_run_reaches_its_handler_without_the_cap_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--dry-run` sync skips the byte scan but still dispatches to sync handlers."""

    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 4096)
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 100\n")

    seen: list[str] = []

    def fake_push(*args, **kwargs):
        seen.append("push")
        return {"ok": True, "dry_run": True}

    def fake_bidir(*args, **kwargs):
        seen.append("bidir")
        return {"ok": True, "dry_run": True}

    import gofile_tool.transfers.sync as sync_mod

    monkeypatch.setattr(sync_mod, "sync_push", fake_push)
    monkeypatch.setattr(sync_mod, "sync_bidirectional", fake_bidir)

    envelope, code, _ = engine_run(
        ["sync", str(source), "--folder-id", "dest", "--dry-run", "--json"]
    )
    assert code == 0 and envelope["ok"]
    assert seen == ["push"]

    envelope, code, _ = engine_run(
        ["sync", str(source), "--folder-id", "dest", "--bidirectional", "--dry-run", "--json"]
    )
    assert code == 0 and envelope["ok"]
    assert seen == ["push", "bidir"]


def test_assert_bytes_planned_skips_policies_without_a_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A policy that only denies commands has no byte limit to enforce."""
    _write_policy(tmp_path, monkeypatch, 'deny = ["delete"]\n')
    assert_bytes_planned(10**12, None)  # no max_bytes_per_run configured


def test_pack_upload_parity_counts_against_the_byte_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parity shards are padded to the chunk size and must fit the cap too."""
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 1000\n")
    source = tmp_path / "small.bin"
    source.write_bytes(b"x" * 10)
    envelope, code, _ = engine_run(["pack-upload", str(source), "--parity-shards", "2", "--json"])
    assert code == 3
    assert envelope["error"]["code"] == "POLICY_DENIED"


def test_archive_upload_preflight_honors_selection_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_service
) -> None:
    """Excluded files must not count against the pre-build byte budget."""
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 2000\n")
    big = tmp_path / "archive-src"
    big.mkdir()
    (big / "huge.bin").write_bytes(b"h" * 5000)
    (big / "tiny.txt").write_text("small")
    export = tmp_path / "guest.key"
    envelope, code, _ = engine_run(
        ["guest", "--export-token", str(export), "--auth-mode", "api", "--json"]
    )
    assert code == 0, envelope
    envelope, code, _ = engine_run(
        [
            "archive-upload",
            str(big),
            "--exclude",
            "huge.bin",
            "--export-token",
            str(tmp_path / "archive-export.key"),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    # Without selection-aware preflight this was POLICY_DENIED (5000 > 2000).
    assert not (code == 3 and envelope.get("error", {}).get("code") == "POLICY_DENIED"), envelope


def test_archive_upload_caps_the_generated_archive_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_service
) -> None:
    """Tar headers/padding can push the real upload over a cap the source fits."""
    _write_policy(tmp_path, monkeypatch, "max_bytes_per_run = 100\n")
    src = tmp_path / "archive-tiny"
    src.mkdir()
    (src / "a.txt").write_text("aa")
    (src / "b.txt").write_text("bb")
    export = tmp_path / "guest.key"
    envelope, code, _ = engine_run(
        ["guest", "--export-token", str(export), "--auth-mode", "api", "--json"]
    )
    assert code == 0, envelope
    envelope, code, _ = engine_run(
        [
            "archive-upload",
            str(src),
            "--archive-compression",
            "none",
            "--export-token",
            str(tmp_path / "archive-export.key"),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    assert code == 3, envelope
    assert envelope["error"]["code"] == "POLICY_DENIED"


def test_archive_upload_counts_the_index_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `.gftidx` sidecar is a second upload in the same run and counts too."""
    from gofile_tool.transfers.archive.upload import archive_upload

    src = tmp_path / "archive-index-src"
    src.mkdir()
    (src / "data.bin").write_bytes(b"d" * 4000)

    class _SpyClient:
        def __init__(self) -> None:
            self.sizes: list[int] = []

        def upload(self, path, folder_id=None, public=False, **kw):
            self.sizes.append(Path(path).stat().st_size)
            return {"file_id": f"f{len(self.sizes)}", "folder_id": folder_id or "root1"}

    # Phase 1 (bypass): measure the real archive + index payload sizes.
    monkeypatch.setenv("GFT_POLICY_BYPASS", "1")
    spy = _SpyClient()
    archive_upload(spy, src, compression="none", with_index=True, policy_file=None)
    assert len(spy.sizes) == 2, spy.sizes
    total = sum(spy.sizes)

    # Phase 2: a cap one byte below the combined payload must deny the run.
    _write_policy(tmp_path, monkeypatch, f"max_bytes_per_run = {total - 1}\n")
    with pytest.raises(GofileError) as excinfo:
        archive_upload(_SpyClient(), src, compression="none", with_index=True, policy_file=None)
    assert excinfo.value.code == "POLICY_DENIED"
