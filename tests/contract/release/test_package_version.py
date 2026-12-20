"""The package version matches the release label."""

from gofile_tool import __version__


def test_version_is_025() -> None:
    assert __version__ == "0.2.5"
