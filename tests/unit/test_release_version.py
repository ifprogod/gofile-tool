"""Release metadata must agree with the runtime and use neutral version labels."""

import re
from pathlib import Path

from gofile_tool import __version__

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_version_matches_project_metadata():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = text.split("[project]", 1)[1].split("[", 1)[0]
    match = re.search(r'^version\s*=\s*"([^\"]+)"', section, re.MULTILINE)
    assert match is not None
    assert match.group(1) == __version__


def test_current_release_has_consistent_neutral_labels():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heading = next(
        (line for line in changelog.splitlines() if line.startswith(f"## {__version__} — ")),
        None,
    )
    assert heading is not None
    for name in ("README.md", "README.en.md"):
        readme = (ROOT / name).read_text(encoding="utf-8")
        assert f"`{__version__}`" in readme
        if heading.endswith("Unreleased"):
            assert "unreleased" in readme.lower()


def test_pypi_sources_and_public_urls_are_release_ready():
    metadata = (ROOT / "pyproject.toml").read_text()
    assert '"Package index" = "https://pypi.org/project/gofile-tool/"' in metadata
    assert '"Release history" = "https://pypi.org/project/gofile-tool/#history"' in metadata
    for name in ("README.md", "README.en.md", "docs/PYPI_OVERVIEW.md", "docs/PYPI_DESCRIPTION.md"):
        text = (ROOT / name).read_text()
        assert f"`{__version__}`" in text
        if name.startswith("README"):
            upcoming = f"## {__version__} — Unreleased" in (ROOT / "CHANGELOG.md").read_text()
            assert ("unreleased" in text.lower()) == upcoming
        else:
            assert "unreleased" not in text.lower()
        assert "chưa được publish" not in text
