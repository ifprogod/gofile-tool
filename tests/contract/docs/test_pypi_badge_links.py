"""PyPI text keeps useful external links and rejects unresolved local links."""

import pytest

from tools.quality.build_pypi_description import render


def test_relative_badge_target_requires_editorial_fix():
    source = "[![License](https://example.invalid/badge.svg)](LICENSE)"
    with pytest.raises(ValueError, match="absolute URLs"):
        render(source)


def test_external_badge_target_remains_clickable():
    source = "[![Version](https://example.invalid/badge.svg)](https://example.invalid/project)"
    assert source in render(source)


def test_relative_links_are_not_silently_converted_to_dead_labels():
    with pytest.raises(ValueError):
        render("[Tiếng Việt](README.vi.md)")
    assert render("[Section](#section)") == "[Section](#section)"
