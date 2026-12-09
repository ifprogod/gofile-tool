"""Crypto: a missing Argon2id backend produces an actionable error."""

from __future__ import annotations

import importlib
from typing import Any

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.transfers import crypto


def test_argon2id_missing_backend_has_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = importlib.import_module

    def fake_import(name: str, package: str | None = None) -> Any:
        if name.endswith(".argon2"):
            raise ImportError("old cryptography")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    with pytest.raises(GofileError, match=r"cryptography>=44"):
        crypto._derive_argon2id_key("correct horse", b"0" * 16)
