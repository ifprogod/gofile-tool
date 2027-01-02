"""Developer tasks are predictable, fail-fast and never invoke a shell."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import dev


@pytest.mark.parametrize("code,expected", [(0, 0), (3, 3), (-9, 1)])
def test_tasks_use_active_interpreter_and_stop_on_failure(monkeypatch, capsys, code, expected):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(dev.subprocess, "run", run)
    assert dev.main(["types"]) == expected
    assert len(calls) == (3 if code == 0 else 1)
    assert calls[0][0][0] == sys.executable
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["cwd"] == dev.ROOT
    assert str(dev.ROOT / "typings") in calls[0][1]["env"]["MYPYPATH"]
    assert "+ " in capsys.readouterr().out


@pytest.mark.parametrize("failure,code", [(KeyboardInterrupt(), 130), (OSError(), 6)])
def test_start_failure_and_interruption(monkeypatch, failure, code):
    def run(*args, **kwargs):
        raise failure

    monkeypatch.setattr(dev.subprocess, "run", run)
    assert dev.main(["lint"]) == code


def test_dry_run_is_side_effect_free_and_build_does_not_publish(monkeypatch, capsys):
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **kw: pytest.fail("dry run executed"))
    assert dev.main(["check", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "--cov-fail-under=100" in output
    assert "upload" not in output and "pip install" not in output
    assert dev.main(["build", "--dry-run"]) == 0
    assert "--no-isolation" in capsys.readouterr().out
    assert dev.commands("check") == tuple(
        cmd for task in dev.CHECK_TASKS for cmd in dev.TASKS[task]
    )


def test_frontend_errors_are_versioned_json_not_raw_argparse_stderr():
    for command in ("profile", "commands", "examples"):
        result = subprocess.run(
            [sys.executable, "-m", "gofile_tool", command, "--secret=DO_NOT_REFLECT", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 2
        payload = json.loads(result.stdout)
        assert payload["error"]["code"] == "INVALID_INPUT"
        assert "DO_NOT_REFLECT" not in result.stdout + result.stderr
        assert not result.stderr


def test_frontend_vocabulary_has_no_missing_dispatch_help_or_catalog_entry(capsys):
    from gofile_tool.cli.catalog import GROUPS
    from gofile_tool.cli.command_help import command_help_text
    from gofile_tool.cli.completion import completion
    from gofile_tool.cli.profiles import dispatch
    from gofile_tool.cli.vocabulary import FRONTEND_NAMES, frontend_command

    catalog = {command for group in GROUPS.values() for command in group}
    for name in FRONTEND_NAMES:
        assert frontend_command(name) in catalog
        assert command_help_text(name).startswith("usage:")
        assert name in completion("bash").split()
        with pytest.raises(SystemExit) as stopped:
            dispatch([name, "--help"])
        assert stopped.value.code == 0
        capsys.readouterr()


def test_ci_reuses_developer_tasks():
    text = (Path(__file__).resolve().parents[3] / ".github/workflows/ci.yml").read_text()
    for name in (*dev.CHECK_TASKS, "build"):
        assert f"python tools/dev.py {name}" in text


def test_required_modules_follow_the_task_and_include_script_gates():
    assert dev.required_modules("lint") == ("ruff",)
    assert dev.required_modules("complexity") == ("radon",)
    assert dev.required_modules("test") == ("pytest", "pytest_cov", "gofile_tool")
    assert dev.required_modules("check")[:2] == ("ruff", "mypy")
    assert "radon" in dev.required_modules("check")


def test_missing_modules_reports_only_what_this_interpreter_lacks(monkeypatch):
    importlib = dev.importlib.util

    def find_spec(name, *args, **kwargs):
        return None if name == "radon" else object()

    monkeypatch.setattr(importlib, "find_spec", find_spec)
    assert dev.missing_modules("complexity") == ("radon",)
    assert dev.missing_modules("lint") == ()


def test_missing_tooling_fails_fast_with_an_actionable_hint(monkeypatch, capsys):
    monkeypatch.setattr(dev, "missing_modules", lambda task: ("radon",))
    started = []
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: started.append(a))

    assert dev.main(["check"]) == 2
    printed = capsys.readouterr().err
    assert "needs modules this interpreter" in printed
    assert "radon" in printed
    assert "requirements-dev.txt" in printed
    assert ".venv/bin/python tools/dev.py check" in printed
    assert started == []


def test_dry_run_does_not_require_the_tooling(monkeypatch, capsys):
    monkeypatch.setattr(dev, "missing_modules", lambda task: ("radon",))
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: pytest.fail("must not run"))
    assert dev.main(["--dry-run", "check"]) == 0
    assert "+ " in capsys.readouterr().out
