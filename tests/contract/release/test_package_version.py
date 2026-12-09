"""The package version matches the release label."""

from gofile_tool import __version__


def test_version_is_035() -> None:
    assert __version__ == "0.3.5"
