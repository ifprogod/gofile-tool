"""Bundled skill validation, installation, frontend dispatch, and helper scripts."""

from __future__ import annotations

from pathlib import Path

import pytest

from gofile_tool import GofileError
from gofile_tool.cli.profiles import dispatch as frontend_dispatch
from gofile_tool.cli.skill_cli import install_skill, validate_bundled_skill
from gofile_tool.skill.scripts import cleanup_locks, preflight_check


def test_skill_check_install_and_helper_scripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    # 5. Bundled Agent Skill validation, CLI (`gft skill`), and helper scripts
    check_res = validate_bundled_skill()
    assert check_res["valid"] is True and len(check_res["verified_scripts"]) == 3
    dest_skills = tmp_path / "agent_skills"
    assert install_skill(dest_skills)["installed"] is True
    assert (dest_skills / "gofile-tool" / "SKILL.md").is_file()
    with pytest.raises(GofileError):
        install_skill(dest_skills, force=False)
    inst_force = install_skill(dest_skills, force=True)
    assert inst_force["installed"] is True
    assert frontend_dispatch(["skill", "check", "--json"]) == 0
    assert frontend_dispatch(["sk", "path", "--json"]) == 0
    assert preflight_check.main(["--out", str(tmp_path)]) == 0
    assert cleanup_locks.main([str(tmp_path)]) == 0
