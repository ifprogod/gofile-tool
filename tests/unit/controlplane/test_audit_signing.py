"""Ed25519-signed audit records: chain plus per-record signatures (`keygen --audit`)."""

from __future__ import annotations

import json
import os
import stat

import pytest

from gofile_tool.controlplane.audit import (
    AUDIT_KEY_ENV,
    AuditLog,
    audit_key_path,
    load_audit_signing_key,
)
from gofile_tool.errors import GofileError
from gofile_tool.transfers.signing import generate_ed25519_keypair, sign_bytes


@pytest.fixture()
def keypair():
    return generate_ed25519_keypair()


def _rewrite_chain(path, *, keep_sigs: bool) -> None:
    """Recompute every hash so the chain validates, dropping signatures unless kept."""
    records = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    from gofile_tool.controlplane.audit import AuditLog as _AL

    previous = "0" * 64
    out = []
    for record in records:
        payload = {k: record.get(k) for k in ("ts", "actor", "action", "details", "prev")}
        payload["prev"] = previous
        new_record = {**payload, "hash": _AL._digest(previous, payload)}
        if keep_sigs and record.get("sig"):
            new_record["sig"] = record["sig"]
        out.append(new_record)
        previous = new_record["hash"]
    path.write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in out),
        encoding="utf-8",
    )


def test_signed_append_and_verify_roundtrip(tmp_path, keypair):
    log = AuditLog(tmp_path / "audit.jsonl", signing_key=keypair["private_key"])
    first = log.append("alice", "controlplane.user.add", subject="bob")
    second = log.append("alice", "controlplane.user.delete", subject="bob")
    assert first["sig"] and second["sig"]
    fresh = AuditLog(tmp_path / "audit.jsonl")
    result = fresh.verify(pubkey_hex=keypair["public_key"])
    assert result["ok"] and result["records"] == 2
    assert result["signatures"] == {"checked": 2, "unsigned": 0}


def test_unsigned_log_still_verifies_without_pubkey(tmp_path, keypair):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.append("alice", "controlplane.user.add", subject="bob")
    fresh = AuditLog(tmp_path / "audit.jsonl")
    assert fresh.verify()["ok"]
    # With a pubkey the unsigned record is tolerated and counted, not rejected.
    result = fresh.verify(pubkey_hex=keypair["public_key"])
    assert result["ok"] and result["signatures"]["unsigned"] == 1


def test_chain_rewrite_without_signatures_is_visible(tmp_path, keypair):
    log = AuditLog(tmp_path / "audit.jsonl", signing_key=keypair["private_key"])
    log.append("alice", "controlplane.user.add", subject="bob")
    log.append("alice", "controlplane.user.delete", subject="bob")
    _rewrite_chain(tmp_path / "audit.jsonl", keep_sigs=False)
    fresh = AuditLog(tmp_path / "audit.jsonl")
    # The hashes now validate: an unsigned chain alone cannot tell the two apart.
    assert fresh.verify()["ok"]
    # Signatures expose the rewrite: every record lost its sig, strict refuses them.
    strict = fresh.verify(pubkey_hex=keypair["public_key"], strict=True)
    assert not strict["ok"] and strict["reason"] == "missing signature"
    tolerant = fresh.verify(pubkey_hex=keypair["public_key"])
    assert tolerant["ok"] and tolerant["signatures"]["unsigned"] == 2


def test_stale_signature_after_payload_rewrite_is_rejected(tmp_path, keypair):
    log = AuditLog(tmp_path / "audit.jsonl", signing_key=keypair["private_key"])
    log.append("alice", "controlplane.user.add", subject="bob")
    log.append("alice", "controlplane.user.add", subject="mallory")
    # An operator rewrites the second record's subject and repairs the whole chain,
    # keeping the original (now stale) signature.
    records = [
        json.loads(line)
        for line in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    records[1]["details"]["subject"] = "eve"
    from gofile_tool.controlplane.audit import AuditLog as _AL

    previous = "0" * 64
    fixed = []
    for record in records:
        payload = {k: record.get(k) for k in ("ts", "actor", "action", "details", "prev")}
        payload["prev"] = previous
        new_record = {**payload, "hash": _AL._digest(previous, payload)}
        if record.get("sig"):
            new_record["sig"] = record["sig"]
        fixed.append(new_record)
        previous = new_record["hash"]
    (tmp_path / "audit.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in fixed),
        encoding="utf-8",
    )
    fresh = AuditLog(tmp_path / "audit.jsonl")
    assert fresh.verify()["ok"]  # chain repaired
    result = fresh.verify(pubkey_hex=keypair["public_key"])
    assert not result["ok"] and result["reason"] == "signature mismatch"
    assert result["broken_at"] == 1


def test_verify_rejects_signature_from_another_key(tmp_path, keypair):
    log = AuditLog(tmp_path / "audit.jsonl", signing_key=keypair["private_key"])
    log.append("alice", "controlplane.user.add", subject="bob")
    other = generate_ed25519_keypair()
    result = AuditLog(tmp_path / "audit.jsonl").verify(pubkey_hex=other["public_key"])
    assert not result["ok"] and result["reason"] == "signature mismatch"


def test_load_signing_key_env_precedence_and_file(tmp_path, monkeypatch, keypair):
    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert load_audit_signing_key() is None
    path = audit_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keypair), encoding="utf-8")
    assert load_audit_signing_key() == keypair["private_key"]
    monkeypatch.setenv(AUDIT_KEY_ENV, "ab" * 32)
    assert load_audit_signing_key() == "ab" * 32


def test_load_signing_key_refuses_symlink_and_garbage(tmp_path, monkeypatch, keypair):
    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    path = audit_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(keypair), encoding="utf-8")
    path.symlink_to(target)
    assert load_audit_signing_key() is None
    path.unlink()
    path.write_text("{not json", encoding="utf-8")
    assert load_audit_signing_key() is None


def test_keygen_audit_writes_private_key_file(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)  # rotation takes the default log's writer lock in cwd
    envelope, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 0 and envelope["ok"]
    data = envelope["data"]
    assert data["algorithm"] == "ed25519"
    assert data["public_key"] and "private_key" not in data
    path = audit_key_path()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["private_key"] and stored["public_key"] == data["public_key"]
    # A second run refuses to clobber the key without --force.
    envelope, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 2 and envelope["error"]["code"] == "COLLISION"
    envelope, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 0 and envelope["ok"]


def test_controlplane_user_add_signs_when_key_available(tmp_path, monkeypatch, keypair):
    from gofile_tool.cli import engine

    monkeypatch.setenv(AUDIT_KEY_ENV, keypair["private_key"])
    audit_file = tmp_path / "audit.jsonl"
    envelope, code, _ = engine.run(
        [
            "controlplane-user-add",
            "bob",
            "--role",
            "viewer",
            "--audit-log",
            str(audit_file),
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    records = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines()]
    assert records and records[0].get("sig")
    result = AuditLog(audit_file).verify(pubkey_hex=keypair["public_key"])
    assert result["ok"] and result["signatures"]["checked"] == 1


def test_audit_verify_cli_with_pubkey_and_strict(tmp_path, monkeypatch, keypair):
    from gofile_tool.cli import engine

    signed = tmp_path / "signed.jsonl"
    AuditLog(signed, signing_key=keypair["private_key"]).append(
        "alice", "controlplane.user.add", subject="bob"
    )
    envelope, code, _ = engine.run(
        ["audit-verify", str(signed), "--verify-pubkey", keypair["public_key"], "--json"]
    )
    assert code == 0 and envelope["ok"]
    assert envelope["data"]["signatures"]["checked"] == 1

    unsigned = tmp_path / "unsigned.jsonl"
    AuditLog(unsigned).append("alice", "controlplane.user.add", subject="bob")
    envelope, code, _ = engine.run(
        [
            "audit-verify",
            str(unsigned),
            "--verify-pubkey",
            keypair["public_key"],
            "--strict",
            "--json",
        ]
    )
    assert code == 5
    assert envelope["error"]["code"] == "INTEGRITY_ERROR"
    assert "missing signature" in envelope["error"]["message"]

    # The untouched signed log still verifies with the plain flag.
    envelope, code, _ = engine.run(
        ["audit-verify", str(signed), "--verify-pubkey", keypair["public_key"], "--json"]
    )
    assert code == 0


def test_sign_bytes_rejects_bad_key_material():
    with pytest.raises(GofileError, match="private key"):
        sign_bytes(b"x", "not-hex")


def test_load_signing_key_ignores_oversized_and_non_object_files(tmp_path, monkeypatch, keypair):
    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    path = audit_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[" + "0" * 9000 + "]", encoding="utf-8")  # over the 8 KiB cap
    assert load_audit_signing_key() is None
    path.write_text("[]", encoding="utf-8")  # valid JSON, wrong shape
    assert load_audit_signing_key() is None
    path.write_text(json.dumps({"private_key": 123}), encoding="utf-8")
    assert load_audit_signing_key() is None


def test_keygen_audit_refuses_symlink_even_with_force(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    path = audit_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "elsewhere.key"
    target.write_text("{}", encoding="utf-8")
    path.symlink_to(target)
    envelope, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "UNSAFE_PATH"


def test_keygen_audit_reports_write_failure(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    def broken_fsync(fd):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", broken_fsync)
    envelope, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 6
    assert envelope["error"]["code"] == "FILESYSTEM_ERROR"


def test_keygen_audit_rejects_wrong_final_mode(tmp_path, monkeypatch):
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(os, "chmod", lambda path, mode: None)  # mode stays wrong
    # Open with a permissive create mode so the post-write check sees 0644.
    real_open = os.open

    def permissive_open(path, flags, mode=0o777, **kwargs):
        return real_open(path, flags, 0o644, **kwargs)

    monkeypatch.setattr(os, "open", permissive_open)
    envelope, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 6
    assert "mode 0600" in envelope["error"]["message"]


def test_keygen_audit_force_refuses_while_log_holds_records(tmp_path, monkeypatch):
    """Rotating the signing key under an existing signed log would strand it.

    `audit-verify --verify-pubkey` checks every signature against one key, so a
    mixed-signature log verifies with neither key — refuse until the log is
    archived.
    """
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    envelope, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 0 and envelope["ok"]

    log = tmp_path / ".gft-controlplane-audit.jsonl"
    log.write_text('{"seq": 1, "action": "test"}\n', encoding="utf-8")
    envelope, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "COLLISION"
    assert "signed records" in envelope["error"]["message"]

    # Archiving the log unblocks the rotation.
    log.unlink()
    envelope, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 0 and envelope["ok"]


def test_keygen_audit_rotation_warns_about_custom_logs(tmp_path, monkeypatch):
    """A forced rotation checks only the default log and says so."""
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    created, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 0, created
    rotated, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 0, rotated
    warnings = rotated["data"].get("warnings") or []
    assert any("custom --audit-log" in w for w in warnings), warnings


def test_keygen_audit_rotation_refusal_mentions_custom_logs(tmp_path, monkeypatch):
    """The refusal tells the operator the custom --audit-log files unchecked."""
    from gofile_tool.cli import engine

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    created, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 0, created
    (tmp_path / ".gft-controlplane-audit.jsonl").write_text('{"hash": "x"}\n', encoding="utf-8")
    envelope, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 2 and envelope["error"]["code"] == "COLLISION"
    assert "--audit-log" in envelope["error"]["message"]


def test_keygen_audit_rotation_holds_the_append_writer_lock(tmp_path, monkeypatch):
    """Rotation must serialize with `AuditLog.append` on the same sidecar lock."""
    from pathlib import Path as _Path

    from gofile_tool.cli import engine
    from gofile_tool.controlplane import audit as audit_mod

    monkeypatch.delenv(AUDIT_KEY_ENV, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    created, code, _ = engine.run(["keygen", "--audit", "--json"])
    assert code == 0, created

    held: list[str] = []
    real_writer_lock = audit_mod._writer_lock

    def _spy(path):
        held.append(_Path(path).name)
        return real_writer_lock(path)

    monkeypatch.setattr(audit_mod, "_writer_lock", _spy)
    rotated, code, _ = engine.run(["keygen", "--audit", "--force", "--json"])
    assert code == 0, rotated
    assert ".gft-controlplane-audit.jsonl.lock" in held


def test_audit_append_signs_with_the_key_loader_result(keypair, tmp_path):
    """A key reloaded under the writer lock replaces a constructor-time key."""
    from gofile_tool.transfers.signing import generate_ed25519_keypair

    old = keypair
    new = generate_ed25519_keypair()
    log_path = tmp_path / "log.jsonl"
    log = AuditLog(log_path, signing_key=old["private_key"], key_loader=lambda: new["private_key"])
    record = log.append("alice", "controlplane.user.add", subject="bob")
    assert record.get("sig")
    # The record authenticates with the freshly loaded key, not the stale one.
    assert AuditLog(log_path).verify(pubkey_hex=new["public_key"])["ok"]
    stale = AuditLog(log_path).verify(pubkey_hex=old["public_key"])
    assert not stale["ok"]
