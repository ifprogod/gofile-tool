"""Skill helper scripts and `python -m gofile_tool`."""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

from gofile_tool import GofileError
from gofile_tool.skill.scripts import cleanup_locks, preflight_check, reconcile_inflight


def test_skill_helper_scripts_and_dunder_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_file = tmp_path / "owner.token"
    tok_file.write_text("tok123\n", encoding="utf-8")
    os.chmod(tok_file, 0o600)

    class _FakeGofileCtx:
        def __init__(self, **_: Any) -> None:
            pass

        def __enter__(self) -> _FakeGofileCtx:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def quota(self) -> dict[str, str]:
            return {"account_id": "a1"}

    # cleanup_locks error + __main__:
    monkeypatch.setattr(
        cleanup_locks,
        "clean_idle_locks",
        lambda target: (_ for _ in ()).throw(GofileError("FILESYSTEM_ERROR", "boom")),
    )
    assert cleanup_locks.main([]) == 6
    monkeypatch.undo()
    monkeypatch.setattr(sys, "argv", ["cleanup_locks.py", str(tmp_path)])
    with pytest.raises(SystemExit) as se1:
        runpy.run_path(cleanup_locks.__file__, run_name="__main__")
    assert se1.value.code == 0

    # preflight_check with --token-file + error + __main__:
    monkeypatch.setattr(preflight_check, "Gofile", _FakeGofileCtx)
    assert preflight_check.main(["--out", str(tmp_path), "--token-file", str(tok_file)]) == 0
    assert (
        preflight_check.main(["--out", str(tmp_path), "--token-file", str(tmp_path / "nope")]) == 6
    )
    monkeypatch.setattr(sys, "argv", ["preflight_check.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as se2:
        runpy.run_path(preflight_check.__file__, run_name="__main__")
    assert se2.value.code == 0

    # reconcile_inflight success + error + __main__:
    monkeypatch.setattr(reconcile_inflight, "Gofile", _FakeGofileCtx)
    monkeypatch.setattr(
        reconcile_inflight,
        "reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    assert (
        reconcile_inflight.main(
            ["--job-dir", str(tmp_path), "--token-file", str(tok_file), "--apply"]
        )
        == 0
    )
    assert (
        reconcile_inflight.main(
            ["--job-dir", str(tmp_path), "--token-file", str(tmp_path / "missing")]
        )
        == 6
    )
    monkeypatch.setattr("gofile_tool.Gofile", _FakeGofileCtx)
    monkeypatch.setattr(
        "gofile_tool.jobs.reconcile.reconcile_upload_job",
        lambda client, jd, apply=False: {"reconciled": True, "applied": apply},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["reconcile_inflight.py", "--job-dir", str(tmp_path), "--token-file", str(tok_file)],
    )
    with pytest.raises(SystemExit) as se3:
        runpy.run_path(reconcile_inflight.__file__, run_name="__main__")
    assert se3.value.code == 0
