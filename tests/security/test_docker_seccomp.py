"""Contract for the opt-in Chromium seccomp profile, not a substitute for kernel tests."""

import json
from pathlib import Path


def test_chromium_profile_keeps_default_deny_and_restricts_namespace_syscalls():
    root = Path(__file__).resolve().parents[2]
    profile = json.loads((root / "docker/seccomp-chromium.json").read_text(encoding="utf-8"))
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    calls = profile["syscalls"]
    assert any(
        r.get("names") == ["clone"]
        and r.get("action") == "SCMP_ACT_ALLOW"
        and r.get("args", [{}])[0].get("value") == 0x0E020000
        for r in calls
    )
    assert any(
        r.get("names") == ["unshare"]
        and r.get("action") == "SCMP_ACT_ALLOW"
        and r.get("args", [{}])[0].get("value") == 0xEFFFFFFF
        for r in calls
    )
    assert not any(
        "setns" in r.get("names", [])
        and r.get("action") == "SCMP_ACT_ALLOW"
        and not r.get("includes")
        for r in calls
    )
    assert any(
        r.get("names") == ["clone3"]
        and r.get("action") == "SCMP_ACT_ERRNO"
        and r.get("errnoRet") == 38
        for r in calls
    )
    assert "include docker/seccomp-chromium.json" in (root / "MANIFEST.in").read_text()
    assert (
        "seccomp=docker/seccomp-chromium.json"
        in (root / ".github/workflows/docker-validation.yml").read_text()
    )


def test_profile_has_no_unconditional_namespace_syscall_allow():
    root = Path(__file__).resolve().parents[2]
    profile = json.loads((root / "docker/seccomp-chromium.json").read_text(encoding="utf-8"))
    for rule in profile["syscalls"]:
        names = set(rule.get("names", []))
        if rule.get("action") != "SCMP_ACT_ALLOW" or not names.intersection(
            {"clone", "clone3", "unshare", "setns"}
        ):
            continue
        assert rule.get("args") or "CAP_SYS_ADMIN" in rule.get("includes", {}).get("caps", [])
