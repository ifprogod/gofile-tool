"""The top-level package: lazy SDK exports and a lazy import in a fresh interpreter."""

from __future__ import annotations

import subprocess
import sys

import pytest

import gofile_tool


def test_top_level_lazy_exports() -> None:
    from gofile_tool.async_client import AsyncGofile
    from gofile_tool.authentication.token_pool import TokenPool

    assert gofile_tool.AsyncGofile is AsyncGofile
    assert gofile_tool.TokenPool is TokenPool
    with pytest.raises(AttributeError):
        _ = gofile_tool.nonexistent_export  # type: ignore[attr-defined]


def test_lazy_top_level_gofile_import():
    """Wave 3: Importing gofile_tool.cli does not eagerly import requests/Gofile."""
    import gofile_tool.cli as cli_pkg

    assert hasattr(gofile_tool, "Gofile")
    assert hasattr(cli_pkg, "main") and hasattr(cli_pkg, "save_token")
    with pytest.raises(AttributeError):
        _ = gofile_tool.NonExistentAttribute  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        _ = cli_pkg.NonExistentAttribute  # type: ignore[attr-defined]

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, gofile_tool.cli; print('requests' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "False"
