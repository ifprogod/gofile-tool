"""Release metadata must agree with the runtime and use neutral version labels."""

import re
from pathlib import Path

from gofile_tool import __version__

ROOT = Path(__file__).resolve().parents[3]


def test_runtime_version_matches_project_metadata():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    section = text.split("[project]", 1)[1].split("[", 1)[0]
    match = re.search(r'^version\s*=\s*"([^\"]+)"', section, re.MULTILINE)
    assert match is not None
    assert match.group(1) == __version__


def test_github_action_metadata_matches_the_release():
    action = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "runs:\n  using: 'composite'" in action
    # The action installs a pinned package version, so it must track the release.
    version_input = re.search(r"^  version:\n((?:    .*\n)+)", action, re.MULTILINE)
    assert version_input is not None
    assert f"default: '{__version__}'" in version_input.group(1)
    # Marketplace actions must pin every third-party action by commit SHA.
    for line in action.splitlines():
        stripped = line.strip()
        if stripped.startswith("uses: "):
            ref = stripped.split("@", 1)[1].split()[0]
            assert re.fullmatch(r"[0-9a-f]{40}", ref), stripped


def test_current_release_has_consistent_neutral_labels():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heading = next(
        (line for line in changelog.splitlines() if line.startswith(f"## {__version__} — ")),
        None,
    )
    assert heading is not None
    for name in ("README.md", "README.vi.md"):
        readme = (ROOT / name).read_text(encoding="utf-8")
        assert f"`{__version__}`" in readme
        if heading.endswith("Unreleased"):
            assert "unreleased" in readme.lower() or "chưa phát hành" in readme.lower()


def test_pypi_sources_and_public_urls_are_release_ready():
    metadata = (ROOT / "pyproject.toml").read_text()
    assert '"Package index" = "https://pypi.org/project/gofile-tool/"' in metadata
    assert '"Release history" = "https://pypi.org/project/gofile-tool/#history"' in metadata
    for name in ("README.md", "README.vi.md", "docs/PYPI_OVERVIEW.md", "docs/PYPI_DESCRIPTION.md"):
        text = (ROOT / name).read_text()
        assert f"`{__version__}`" in text
        if name.startswith("README"):
            upcoming = (
                "## Unreleased" in (ROOT / "CHANGELOG.md").read_text()
                or f"## {__version__} — Unreleased" in (ROOT / "CHANGELOG.md").read_text()
            )
            assert ("unreleased" in text.lower() or "chưa phát hành" in text.lower()) == upcoming
        else:
            assert "unreleased" not in text.lower()
        assert "chưa được publish" not in text


def _table(text: str, name: str) -> str:
    match = re.search(rf"^\[{re.escape(name)}\]\n(.*?)(?=^\[|\Z)", text, re.DOTALL | re.MULTILINE)
    assert match is not None, name
    return match.group(1)


def test_project_metadata_is_complete():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    project = _table(text, "project")
    assert re.search(r'^authors\s*=\s*\[\{name = "[^"]+"\}\]$', project, re.MULTILINE)
    keywords = re.search(r"^keywords\s*=\s*\[(.*?)\]$", project, re.MULTILINE | re.DOTALL)
    assert keywords is not None
    assert '"gofile"' in keywords.group(1)
    for classifier in (
        "Development Status :: 4 - Beta",
        "Environment :: Console",
        "Intended Audience :: Developers",
        "Operating System :: POSIX",
        "Programming Language :: Python :: 3 :: Only",
        "Topic :: Communications :: File Sharing",
        "Typing :: Typed",
    ):
        assert f'"{classifier}"' in project
    # PEP 639: the license expression replaces the deprecated license classifier.
    assert "License :: OSI Approved" not in project
    # The per-version classifiers state the supported range (Python 3.11 to 3.14).
    assert set(re.findall(r'"Programming Language :: Python :: 3\.(\d+)"', project)) == {
        "11",
        "12",
        "13",
        "14",
    }
    urls = dict(
        re.findall(r'^"([^"]+)"\s*=\s*"([^"]+)"$', _table(text, "project.urls"), re.MULTILINE)
    )
    assert urls["Package index"] == "https://pypi.org/project/gofile-tool/"
    assert urls["Release history"] == "https://pypi.org/project/gofile-tool/#history"
    for label in ("Homepage", "Repository", "Issues", "Changelog", "Security"):
        assert urls[label].startswith("https://github.com/ifprogod/gofile-tool")
    assert all(value.startswith("https://") for value in urls.values())
