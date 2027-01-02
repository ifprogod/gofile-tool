"""Layout contract for the repository root, gate anchors, docs, and the runtime package."""

import filecmp
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

ROOT_FILES = (
    ".dockerignore",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    ".mailmap",
    ".pr_agent.toml",
    "CHANGELOG.md",
    "CITATION.cff",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "Dockerfile",
    "LICENSE",
    "MANIFEST.in",
    "NOTICE",
    "README.md",
    "README.vi.md",
    "SECURITY.md",
    "pyproject.toml",
    "setup.cfg",
)
ROOT_DIRS = (
    ".githooks",
    ".github",
    ".ssh",
    "Formula",
    "LICENSES",
    "constraints",
    "docker",
    "docs",
    "examples",
    "skills",
    "src",
    "tests",
    "tools",
    "typings",
    "web",
)
# Build, cache, and release output that may appear in a working tree but is never source.
IGNORED_ROOT = {
    ".cache",
    ".coverage",
    ".git",
    ".hypothesis",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "artifacts",
    "build",
    "dist",
    "htmlcov",
    "release",
    "reports",
    "site",
    # Audit evidence and generated reports are session work products, not source or release files.
    "_audit",
}

# Anchored tooling: the quality gate, docs gate, and smoke harnesses never move.
QUALITY_TOOLS = (
    "audit_project_structure.py",
    "benchmark_rate.py",
    "benchmark_local_download.py",
    "benchmark_mcp_local.py",
    "benchmark_streaming.py",
    "build_mcp_bundle.py",
    "build_pypi_description.py",
    "check_docs.py",
    "check_i18n_coverage.py",
    "check_links.py",
    "check_site_stats.py",
    "complexity_gate.py",
    "doc_rules.py",
    "check_doc_parity.py",
    "check_release_artifacts.py",
    "environment_evidence.py",
    "generate_cli_reference.py",
    "profile_local_download.py",
    "release_provenance.py",
    "reproducible_sdist.py",
    "run_python_matrix.py",
    "scan_doc_pairs.py",
    "score_mcp_surface.py",
    "scan_vi_cli_reference.py",
    "streaming_fixture.py",
)
SMOKE_TOOLS = (
    "validate_live_cycle.py",
    "validate_live_management.py",
    "validate_live_mcp.py",
    "validate_live_transfers.py",
    "validate_live_upload_jobs.py",
)

DOCS = (
    "docs/PYPI_DESCRIPTION.md",
    "docs/PYPI_OVERVIEW.md",
    "docs/README.md",
    "docs/README.vi.md",
    "docs/ROADMAP.md",
    "docs/ROADMAP.vi.md",
    "docs/assets/cli-preview.svg",
    "docs/assets/favicon.svg",
    "docs/assets/javascripts/extra.js",
    "docs/assets/logo.svg",
    "docs/assets/og.png",
    "docs/assets/progress-bar.gif",
    "docs/assets/quickstart.gif",
    "docs/assets/stylesheets/extra.css",
    "docs/development/architecture.md",
    "docs/development/architecture.vi.md",
    "docs/development/free-automation.md",
    "docs/development/free-automation.vi.md",
    "docs/development/layout-map.md",
    "docs/development/layout-map.vi.md",
    "docs/development/releasing.md",
    "docs/development/releasing.vi.md",
    "docs/development/testing.md",
    "docs/development/testing.vi.md",
    "docs/development/verification.md",
    "docs/development/verification.vi.md",
    "docs/development/workflow.md",
    "docs/development/workflow.vi.md",
    "docs/development/workspace.md",
    "docs/development/workspace.vi.md",
    "docs/ecosystem/gofile-projects.md",
    "docs/ecosystem/gofile-projects.vi.md",
    "docs/guides/cli-upload.md",
    "docs/guides/cli-upload.vi.md",
    "docs/guides/cli-workflows.md",
    "docs/guides/cli-workflows.vi.md",
    "docs/guides/cookbook.md",
    "docs/guides/cookbook.vi.md",
    "docs/guides/downloads.md",
    "docs/guides/downloads.vi.md",
    "docs/guides/faq.md",
    "docs/guides/faq.vi.md",
    "docs/guides/free-vs-premium.md",
    "docs/guides/free-vs-premium.vi.md",
    "docs/guides/gofile-api-compatibility.md",
    "docs/guides/gofile-api-compatibility.vi.md",
    "docs/guides/gofile-token-rotation.md",
    "docs/guides/gofile-token-rotation.vi.md",
    "docs/guides/cheatsheet.md",
    "docs/guides/cheatsheet.vi.md",
    "docs/guides/installation.md",
    "docs/guides/installation.vi.md",
    "docs/guides/mcp.md",
    "docs/guides/mcp.vi.md",
    "docs/guides/migration.md",
    "docs/guides/migration.vi.md",
    "docs/guides/operations-and-queue.md",
    "docs/guides/operations-and-queue.vi.md",
    "docs/guides/policy-and-guardrails.md",
    "docs/guides/policy-and-guardrails.vi.md",
    "docs/guides/python-sdk.md",
    "docs/guides/python-sdk.vi.md",
    "docs/guides/quickstart.md",
    "docs/guides/quickstart.vi.md",
    "docs/guides/rclone.md",
    "docs/guides/rclone.vi.md",
    "docs/guides/troubleshooting.md",
    "docs/guides/troubleshooting.vi.md",
    "docs/index.md",
    "docs/index.vi.md",
    "docs/llms.txt",
    "docs/reference/automation-contract.md",
    "docs/reference/automation-contract.vi.md",
    "docs/reference/cli-options.md",
    "docs/reference/cli-options.vi.md",
    "docs/reference/cli.md",
    "docs/reference/cli.vi.md",
    "docs/reference/gofile-api-audit.md",
    "docs/reference/gofile-api-audit.vi.md",
    "docs/reference/gofile-api-inventory.md",
    "docs/reference/gofile-api-inventory.vi.md",
    "docs/reference/limits.md",
    "docs/reference/limits.vi.md",
    "docs/robots.txt",
    "docs/blog/automating-gofile-uploads.md",
    "docs/blog/automating-gofile-uploads.vi.md",
    "docs/tutorials/cicd-and-agent-automation.md",
    "docs/tutorials/cicd-and-agent-automation.vi.md",
)


def test_root_entries_are_exact() -> None:
    entries = {path.name for path in ROOT.iterdir()} - IGNORED_ROOT
    assert entries == set(ROOT_FILES) | set(ROOT_DIRS)


def test_gate_anchors_stay_in_place() -> None:
    assert (ROOT / "tools/dev.py").is_file()
    assert sorted(path.name for path in (ROOT / "tools/quality").glob("*.py")) == sorted(
        QUALITY_TOOLS
    )
    assert sorted(path.name for path in (ROOT / "tools/smoke").glob("*.py")) == sorted(SMOKE_TOOLS)


def test_task_runner_references_existing_scripts() -> None:
    text = (ROOT / "tools/dev.py").read_text(encoding="utf-8")
    referenced = sorted(set(re.findall(r'"(tools/[a-z_]+/[a-z_]+\.py)"', text)))
    assert referenced, "tools/dev.py must keep its quality script references"
    for name in referenced:
        assert (ROOT / name).is_file(), name


def test_docs_tree_is_exact() -> None:
    actual = sorted(
        path.relative_to(ROOT).as_posix() for path in (ROOT / "docs").rglob("*") if path.is_file()
    )
    assert actual == sorted(DOCS)


def test_runtime_package_has_no_stray_file() -> None:
    package = ROOT / "src/gofile_tool"
    for path in sorted(package.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(package).as_posix()
        assert path.suffix in {".py", ".json", ".typed", ".md"}, relative
        if path.suffix == ".json":
            assert relative == "schema.json"
        if path.suffix == ".typed":
            assert relative == "py.typed"
        if path.suffix == ".md":
            assert relative.startswith("skill/")


def test_bundled_skill_mirrors_repository_skill() -> None:
    bundled = ROOT / "src/gofile_tool/skill"
    repository = ROOT / "skills/gofile-tool"
    names = sorted(
        path.relative_to(repository).as_posix()
        for path in repository.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    mirrored = sorted(
        path.relative_to(bundled).as_posix()
        for path in bundled.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    assert mirrored == names
    for name in names:
        assert filecmp.cmp(repository / name, bundled / name, shallow=False), name


def test_generated_output_is_ignored() -> None:
    patterns = (
        ".venv/",
        ".cache/",
        "__pycache__/",
        "*.egg-info/",
        "build/",
        "dist/",
        "reports/",
        "artifacts/",
        "/release/",
    )
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert [pattern for pattern in patterns if pattern not in lines] == []
