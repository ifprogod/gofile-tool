"""Protect strict typing CI gates for security and presentation adapters."""

from pathlib import Path

import pytest

from tools.dev import commands


@pytest.mark.parametrize(
    "module",
    [
        "src/gofile_tool/client/__init__.py",
        "src/gofile_tool/filesystem/locks.py",
        "src/gofile_tool/filesystem/store/__init__.py",
        "src/gofile_tool/filesystem/source.py",
        "src/gofile_tool/filesystem/paths.py",
        "src/gofile_tool/jobs/journal/__init__.py",
        "src/gofile_tool/transfers/refresh.py",
        "src/gofile_tool/transfers/download_worker/__init__.py",
        "src/gofile_tool/transfers/download.py",
        "src/gofile_tool/transfers/upload_stream.py",
        "src/gofile_tool/transfers/upload.py",
        "src/gofile_tool/transfers/upload_plan.py",
        "src/gofile_tool/transfers/upload_tree/__init__.py",
        "src/gofile_tool/cli/output.py",
        "src/gofile_tool/api/network_probe.py",
        "src/gofile_tool/api/management.py",
        "src/gofile_tool/api/contents/__init__.py",
        "src/gofile_tool/api/transport/__init__.py",
        "src/gofile_tool/authentication/provider.py",
        "src/gofile_tool/authentication/browser.py",
        "src/gofile_tool/cli/engine/__init__.py",
        "src/gofile_tool/cli/extended_commands/__init__.py",
        "src/gofile_tool/cli/commands.py",
        "src/gofile_tool/cli/subprocess_worker.py",
        "src/gofile_tool/cli/supervisor/__init__.py",
        "src/gofile_tool/integrations/mcp/execution.py",
        "src/gofile_tool/integrations/mcp/server/__init__.py",
        "src/gofile_tool/integrations/mcp/policy.py",
        "src/gofile_tool/integrations/mcp/launcher.py",
    ],
)
def test_ci_strict_gate_checks_module(module):
    workflow = (Path(__file__).resolve().parents[3] / ".github/workflows/tests.yml").read_text()
    assert "python tools/dev.py types" in workflow
    targets = [arg for command in commands("types") for arg in command if arg.startswith("src/")]
    assert (Path(__file__).resolve().parents[3] / module).is_file()
    assert any(module == target or module.startswith(target + "/") for target in targets)


def test_partial_third_party_stubs_are_in_sdist_manifest():
    root = Path(__file__).resolve().parents[3]
    assert "recursive-include typings *.pyi" in (root / "MANIFEST.in").read_text()
    assert (root / "typings/requests_toolbelt/multipart/encoder.pyi").is_file()


def test_ci_strict_gate_checks_entire_runtime():
    workflow = (Path(__file__).resolve().parents[3] / ".github/workflows/tests.yml").read_text()
    assert "- run: python tools/dev.py types\n" in workflow
    assert ("-m", "mypy", "--strict", "src/gofile_tool") in commands("types")
    assert 'python -m pip install -e ".[dev,all]" --no-deps --no-build-isolation' in workflow


def test_runtime_package_advertises_pep_561_typing():
    root = Path(__file__).resolve().parents[3]
    assert (root / "src/gofile_tool/py.typed").is_file()
    pyproject = (root / "pyproject.toml").read_text()
    assert '"schema.json"' in pyproject
    assert '"py.typed"' in pyproject


def test_ci_strict_gate_checks_document_generator_and_examples():
    workflow = (Path(__file__).resolve().parents[3] / ".github/workflows/tests.yml").read_text()
    assert "python tools/dev.py types" in workflow
    assert ("-m", "mypy", "--strict", "--explicit-package-bases", "tools", "examples") in commands(
        "types"
    )


def test_ci_strict_gate_checks_all_maintenance_and_fixture():
    workflow = (Path(__file__).resolve().parents[3] / ".github/workflows/tests.yml").read_text()
    assert "python tools/dev.py types" in workflow
    assert ("-m", "mypy", "--strict", "--explicit-package-bases", "tools", "examples") in commands(
        "types"
    )
    assert ("-m", "mypy", "--strict", "tests/fixtures/service.py") in commands("types")
