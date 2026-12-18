"""Signed plan tokens: canonical hashing, HMAC roundtrip, and stale-tree rejection."""

from __future__ import annotations

import os
import stat
import time

import pytest

from gofile_tool import __version__
from gofile_tool.errors import GofileError
from gofile_tool.transfers import plan_token as pt
from gofile_tool.transfers.upload_plan import plan_upload


@pytest.fixture()
def config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    return tmp_path / "xdg"


def _sample_plan() -> dict:
    return {
        "planned": True,
        "operation": "upload",
        "files": [
            {
                "ok": True,
                "planned": True,
                "name": "a.txt",
                "path": "a.txt",
                "file": "a.txt",
                "size": 3,
            }
        ],
        "directories": [],
        "total": 1,
        "total_bytes": 3,
        "scanned_entries": 1,
        "failed": 0,
    }


def test_plan_hash_is_stable_and_key_order_independent():
    first = _sample_plan()
    second = dict(reversed(list(_sample_plan().items())))
    assert pt.compute_plan_hash(first) == pt.compute_plan_hash(second)


def test_plan_hash_changes_when_tree_changes():
    before = _sample_plan()
    after = _sample_plan()
    after["files"][0]["size"] = 4
    assert pt.compute_plan_hash(before) != pt.compute_plan_hash(after)


def test_sign_and_verify_roundtrip(config_home):
    plan = _sample_plan()
    token = pt.sign_plan_token(pt.compute_plan_hash(plan), ttl_seconds=60)
    payload = pt.verify_plan_token(token, plan)
    assert payload["plan_hash"] == pt.compute_plan_hash(plan)
    assert payload["tool_version"] == __version__


def test_secret_key_is_created_private_and_reused(config_home):
    plan = _sample_plan()
    token = pt.sign_plan_token(pt.compute_plan_hash(plan))
    key = pt.key_path()
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600
    # A second signing reuses the same secret, so the first token still verifies.
    pt.sign_plan_token(pt.compute_plan_hash(plan))
    pt.verify_plan_token(token, plan)


def test_read_key_rejects_group_readable_permissions(config_home):
    """A world/group-readable signing key must fail closed, not be used as-is."""
    key = pt.key_path()
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_bytes(b"k" * 32)
    key.chmod(0o644)
    with pytest.raises(GofileError, match="group or others"):
        pt._read_key(key)
    key.chmod(0o600)
    assert bytes(pt._read_key(key)) == b"k" * 32


def test_verify_rejects_expired_token(config_home):
    plan = _sample_plan()
    past = int(time.time()) - 120
    token = pt.sign_plan_token(pt.compute_plan_hash(plan), ttl_seconds=60, now=past)
    with pytest.raises(GofileError, match="expired"):
        pt.verify_plan_token(token, plan)


def test_verify_rejects_token_from_other_version(config_home, monkeypatch):
    plan = _sample_plan()
    token = pt.sign_plan_token(pt.compute_plan_hash(plan))
    monkeypatch.setattr(pt, "__version__", "0.0.0-other")
    with pytest.raises(GofileError, match="different gofile-tool version"):
        pt.verify_plan_token(token, plan)


def test_verify_rejects_tampered_signature(config_home):
    plan = _sample_plan()
    prefix, raw, sig = pt.sign_plan_token(pt.compute_plan_hash(plan)).split(".")
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    with pytest.raises(GofileError, match="signature mismatch"):
        pt.verify_plan_token(f"{prefix}.{raw}.{flipped}", plan)


def test_verify_rejects_stale_tree(config_home):
    plan = _sample_plan()
    token = pt.sign_plan_token(pt.compute_plan_hash(plan))
    plan["files"][0]["size"] = 999
    with pytest.raises(GofileError, match="stale"):
        pt.verify_plan_token(token, plan)


def test_sign_rejects_non_positive_ttl(config_home):
    with pytest.raises(GofileError, match="TTL"):
        pt.sign_plan_token("0" * 64, ttl_seconds=0)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not-a-token",
        "gftplan1.onlytwo",
        "otherplan1.aa.bb",
        "gftplan1.!!!.bb",
        "gftplan1." + pt._b64u_encode(b"not json") + ".bb",
        "gftplan1." + pt._b64u_encode(b'{"plan_hash": 1}') + ".bb",
        "gftplan1." + pt._b64u_encode(b"[1,2]") + ".bb",
        "x" * (pt.MAX_TOKEN_BYTES + 1),
    ],
)
def test_verify_rejects_malformed_tokens(config_home, token):
    with pytest.raises(GofileError, match="(?i)plan token|Malformed"):
        pt.verify_plan_token(token, _sample_plan())


def test_verify_rejects_non_string_token(config_home):
    with pytest.raises(GofileError, match="Malformed"):
        pt.verify_plan_token(12345, _sample_plan())  # type: ignore[arg-type]


def test_symlinked_key_is_refused(config_home, tmp_path):
    pt.key_path().parent.mkdir(parents=True, exist_ok=True)
    real = tmp_path / "elsewhere.key"
    real.write_bytes(b"k" * 32)
    pt.key_path().symlink_to(real)
    with pytest.raises(GofileError, match="symlink"):
        pt.sign_plan_token("0" * 64)


def test_oversized_key_is_refused(config_home):
    pt.key_path().parent.mkdir(parents=True, exist_ok=True)
    pt.key_path().write_bytes(b"k" * (pt.MAX_KEY_BYTES + 1))
    with pytest.raises(GofileError, match="not a valid key"):
        pt.sign_plan_token("0" * 64)


def test_key_directory_is_refused(config_home):
    pt.key_path().mkdir(parents=True, exist_ok=True)
    with pytest.raises(GofileError, match="not a valid key"):
        pt.sign_plan_token("0" * 64)


def test_create_key_race_uses_winner(config_home, tmp_path):
    path = pt.key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"w" * 32)
    # A real race winner is created 0600 (O_CREAT mode); mirror that so the
    # permission check in `_read_key` accepts the file.
    path.chmod(0o600)
    # Simulate losing the O_EXCL race: creation path must fall back to reading the winner.
    winner = pt._create_key(path)
    assert bytes(winner) == b"w" * 32


def test_dry_run_adds_plan_hash_and_token(tmp_path, config_home, monkeypatch):
    from gofile_tool.cli import engine

    local = tmp_path / "note.txt"
    local.write_text("plan me")
    envelope, code, _ = engine.run(["upload", str(local), "--dry-run", "--sign-plan", "--json"])
    assert code == 0 and envelope["ok"]
    plan = envelope["data"]
    assert plan["plan_hash"] == pt.compute_plan_hash(
        {k: v for k, v in plan.items() if k not in {"plan_hash", "plan_token"}}
    )
    fresh = plan_upload(str(local))
    payload = pt.verify_plan_token(plan["plan_token"], fresh)
    assert payload["plan_hash"] == plan["plan_hash"]


def test_dry_run_without_sign_plan_has_hash_only(tmp_path, config_home, monkeypatch):
    from gofile_tool.cli import engine

    local = tmp_path / "note.txt"
    local.write_text("plan me")
    envelope, code, _ = engine.run(["upload", str(local), "--dry-run", "--json"])
    assert code == 0 and envelope["ok"]
    assert "plan_hash" in envelope["data"]
    assert "plan_token" not in envelope["data"]


def test_sign_plan_requires_dry_run(tmp_path, config_home):
    from gofile_tool.cli import engine

    local = tmp_path / "note.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(["upload", str(local), "--sign-plan", "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--sign-plan requires --dry-run" in envelope["error"]["message"]


def test_plan_token_rejected_with_dry_run(tmp_path, config_home):
    from gofile_tool.cli import engine

    local = tmp_path / "note.txt"
    local.write_text("x")
    envelope, code, _ = engine.run(
        ["upload", str(local), "--dry-run", "--plan-token", "gftplan1.a.b", "--json"]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--plan-token" in envelope["error"]["message"]


def test_plan_token_stale_tree_fails_before_upload(tmp_path, config_home, fake_service):
    from gofile_tool.cli import engine

    local = tmp_path / "note.txt"
    local.write_text("original")
    signed, code, _ = engine.run(["upload", str(local), "--dry-run", "--sign-plan", "--json"])
    assert code == 0
    token = signed["data"]["plan_token"]
    local.write_text("changed after signing")
    envelope, code, _ = engine.run(["upload", str(local), "--plan-token", token, "--json"])
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "stale" in envelope["error"]["message"]


def test_plan_token_allows_unchanged_tree_upload(tmp_path, config_home, fake_service):
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    local = tmp_path / "note.txt"
    local.write_text("stable content")
    signed, code, _ = engine.run(["upload", str(local), "--dry-run", "--sign-plan", "--json"])
    assert code == 0
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--plan-token",
            signed["data"]["plan_token"],
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    assert code == 0 and envelope["ok"]
    assert envelope["data"]["verified_remote"] is True


def _signed_raw(raw: bytes) -> str:
    """Build a token whose signature is valid for arbitrary payload bytes."""
    import base64 as b64mod
    import hashlib as hl
    import hmac as hm

    secret = pt._load_secret()
    sig = hm.new(bytes(secret), raw, hl.sha256).digest()

    def enc(payload: bytes) -> str:
        return b64mod.urlsafe_b64encode(payload).rstrip(b"=").decode()

    return f"{pt.TOKEN_PREFIX}.{enc(raw)}.{enc(sig)}"


def test_verify_rejects_invalid_base64url(config_home):
    # A single base64url character can never be valid padding.
    with pytest.raises(GofileError, match="invalid base64url"):
        pt.verify_plan_token("gftplan1.A.bb", _sample_plan())


def test_verify_rejects_non_json_payload_with_valid_signature(config_home):
    token = _signed_raw(b"this is not json at all")
    with pytest.raises(GofileError, match="not JSON"):
        pt.verify_plan_token(token, _sample_plan())


def test_verify_rejects_payload_without_plan_hash(config_home):
    token = _signed_raw(b'{"expires_at": 4102444800}')
    with pytest.raises(GofileError, match="plan_hash"):
        pt.verify_plan_token(token, _sample_plan())


def test_verify_bytes_rejects_malformed_signatures(config_home):
    from gofile_tool.transfers.signing import generate_ed25519_keypair, verify_bytes

    kp = generate_ed25519_keypair()
    assert not verify_bytes(b"msg", "zz", kp["public_key"])  # not hex
    assert not verify_bytes(b"msg", "ab" * 10, kp["public_key"])  # wrong length


def test_empty_plan_token_is_rejected_not_ignored(tmp_path):
    """`--plan-token "$TOKEN"` with an empty variable must reach verification.

    The old truthiness check skipped the guard entirely, uploading without the
    stale-plan protection the flag promises.
    """
    from gofile_tool.cli import engine

    local = tmp_path / "guarded.txt"
    local.write_text("guarded payload")
    envelope, code, _ = engine.run(["upload", str(local), "--plan-token", "", "--json"])
    assert code != 0
    assert envelope["error"]["code"] == "INVALID_INPUT"


def test_empty_plan_token_blocks_dry_run(tmp_path):
    from gofile_tool.cli import engine

    local = tmp_path / "guarded2.txt"
    local.write_text("guarded payload")
    envelope, code, _ = engine.run(
        ["upload", str(local), "--plan-token", "", "--dry-run", "--json"]
    )
    assert code != 0
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "--plan-token" in envelope["error"]["message"]


def test_plan_token_rejects_source_drift_between_verify_and_send(
    tmp_path, config_home, fake_service, monkeypatch
):
    """Execution must re-plan and match the verified token right before sending.

    Verification alone leaves a window where another process can change the
    source: the token is accepted, then different content is uploaded.
    """
    from gofile_tool.cli import commands as commands_mod
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    local = tmp_path / "drift.txt"
    local.write_text("original content")
    signed, code, _ = engine.run(["upload", str(local), "--dry-run", "--sign-plan", "--json"])
    assert code == 0
    token = signed["data"]["plan_token"]

    real_plan_upload = commands_mod.plan_upload
    calls = {"n": 0}

    def mutating_plan(target, **kwargs):
        calls["n"] += 1
        if calls["n"] >= 2:
            # Between verification and the pre-send recheck, the file changes.
            local.write_text("swapped content, same path")
        return real_plan_upload(target, **kwargs)

    monkeypatch.setattr(commands_mod, "plan_upload", mutating_plan)
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--plan-token",
            token,
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    assert code == 2
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "changed after --plan-token verification" in envelope["error"]["message"]


def test_plan_token_binds_identities_to_the_opened_file(
    tmp_path, config_home, fake_service, monkeypatch
):
    """A swap AFTER the pre-send recheck must fail at open, not upload silently.

    The drift recheck returns fresh identities; `upload` binds them to the
    descriptor it opens, closing the check-then-open window.
    """
    from gofile_tool.cli import commands as commands_mod
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    local = tmp_path / "bound.txt"
    local.write_text("original content")
    signed, code, _ = engine.run(["upload", str(local), "--dry-run", "--sign-plan", "--json"])
    assert code == 0
    token = signed["data"]["plan_token"]

    real_plan_upload = commands_mod.plan_upload
    calls = {"n": 0}

    def mutating_plan(target, **kwargs):
        calls["n"] += 1
        plan = real_plan_upload(target, **kwargs)
        if calls["n"] >= 2:
            # After the recheck computed the plan, the file is replaced.
            local.write_text("swapped after the recheck")
        return plan

    monkeypatch.setattr(commands_mod, "plan_upload", mutating_plan)
    envelope, code, _ = engine.run(
        [
            "upload",
            str(local),
            "--plan-token",
            token,
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    assert code != 0
    assert envelope["error"]["code"] == "INTEGRITY_ERROR"
    assert "upload plan" in envelope["error"]["message"]


def test_prepare_job_rejects_plan_hash_drift(tmp_path):
    """`expected_plan_hash` binds prepare_job's fresh plan to the verified token.

    The token is verified (and re-checked) before `upload_tree` runs, but the
    tree plans again inside `prepare_job`: a change in that window must fail
    instead of uploading content the token never covered.
    """
    from gofile_tool.errors import GofileError
    from gofile_tool.transfers.plan_token import compute_plan_hash
    from gofile_tool.transfers.upload_tree.prepare import prepare_job
    from tests.support.repo_client import InMemoryGofileRepoClient

    src = tmp_path / "tree"
    src.mkdir()
    (src / "a.txt").write_text("verified content")
    client = InMemoryGofileRepoClient()
    verified = compute_plan_hash(plan_upload(src, recursive=True))

    # Unchanged source: the binding accepts the plan (hashing included).
    job = prepare_job(
        client,
        str(src),
        "DEST1",
        str(tmp_path / "job-ok"),
        workers=1,
        expected_plan_hash=verified,
    )
    assert job.plan["total"] == 1

    # A change between the token recheck and prepare must be rejected.
    (src / "a.txt").write_text("swapped before prepare")
    with pytest.raises(GofileError) as excinfo:
        prepare_job(
            client,
            str(src),
            "DEST1",
            str(tmp_path / "job-bad"),
            workers=1,
            expected_plan_hash=verified,
        )
    assert excinfo.value.code == "INVALID_INPUT"
    assert "changed after --plan-token verification" in str(excinfo.value)


def test_plan_token_tree_command_binds_expected_plan_hash(
    tmp_path, config_home, fake_service, monkeypatch
):
    """The recursive upload command forwards the verified hash into prepare_job."""
    from gofile_tool.cli import commands as commands_mod
    from gofile_tool.cli import engine

    key = tmp_path / "guest.key"
    created, code, _ = engine.run(["guest", "--export-token", str(key), "--auth-mode", "api"])
    assert code == 0 and created["ok"]
    src = tmp_path / "tree"
    src.mkdir()
    (src / "a.txt").write_text("tree content")
    job_dir = tmp_path / "job"
    signed, code, _ = engine.run(
        [
            "upload",
            str(src),
            "--recursive",
            "--job-dir",
            str(job_dir),
            "--dry-run",
            "--sign-plan",
            "--json",
        ]
    )
    assert code == 0, signed
    token = signed["data"]["plan_token"]

    import gofile_tool.transfers.upload_tree.prepare as prepare_mod

    real_plan_upload = commands_mod.plan_upload
    calls = {"n": 0}

    def mutating_plan(target, **kwargs):
        calls["n"] += 1
        if calls["n"] >= 3:
            # prepare_job's fresh plan must see the changed source.
            (src / "a.txt").write_text("changed before prepare")
        return real_plan_upload(target, **kwargs)

    monkeypatch.setattr(commands_mod, "plan_upload", mutating_plan)
    # prepare_job imports plan_upload into its own module namespace.
    monkeypatch.setattr(prepare_mod, "plan_upload", mutating_plan)
    envelope, code, _ = engine.run(
        [
            "upload",
            str(src),
            "--recursive",
            "--job-dir",
            str(job_dir),
            "--folder-id",
            "FLD1",
            "--plan-token",
            token,
            "--token-file",
            str(key),
            "--auth-mode",
            "api",
            "--json",
        ]
    )
    assert code == 2, envelope
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert "changed after --plan-token verification" in envelope["error"]["message"]
