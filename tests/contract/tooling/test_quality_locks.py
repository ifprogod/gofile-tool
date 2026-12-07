"""Quality/release locks are scoped to Linux Python 3.13, not library consumers."""

import re
from pathlib import Path

import pytest


@pytest.mark.parametrize("name", ["quality-py313-linux", "release-py313-linux"])
def test_toolchain_lock_has_pins_hashes_and_no_remote_index_override(name):
    root = Path(__file__).resolve().parents[3]
    text = (root / "constraints" / (name + ".txt")).read_text()
    assert "--index-url" not in text
    assert "--trusted-host" not in text
    pins = re.findall(r"^([a-zA-Z0-9][^\n]*==[^\n]+)((?:\n[ \t].*)*)", text, re.MULTILINE)
    assert pins
    assert "setuptools==" in text
    assert "wheel==" in text
    for requirement, continuation in pins:
        assert "--hash=sha256:" in requirement + continuation
