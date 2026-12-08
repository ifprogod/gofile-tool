"""Output: the rendered payload path."""

from __future__ import annotations

import pytest

from gofile_tool.cli import output


def test_output_rendered_payload(capsys: pytest.CaptureFixture[str]) -> None:
    envelope = output.empty_envelope()
    envelope.update(ok=True, command="tui", data={"rendered": "plain text"})
    output.emit(envelope, "rich", True)
    captured = capsys.readouterr()
    assert "plain text" in captured.out
