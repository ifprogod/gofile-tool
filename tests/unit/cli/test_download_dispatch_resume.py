"""Download dispatch: resume with segments."""

from __future__ import annotations

from typing import Any

from gofile_tool.cli import output
from gofile_tool.cli.parser import build_parser


def test_download_dispatch_resume_segments() -> None:
    from gofile_tool.cli import commands

    captured: dict[str, Any] = {}

    class Client:
        def download(self, code: str, outdir: Any, **kwargs: Any) -> list[dict[str, Any]]:
            captured.update(kwargs)
            return [{"ok": True}]

    args = build_parser().parse_args(
        ["download", "abc", "--segments", "2", "--resume-segments", "--adaptive-schedule"]
    )
    envelope = output.empty_envelope()
    result = commands.execute(Client(), args, None, envelope)
    assert result["failed"] == 0
    assert captured["segments"] == 2
    assert captured["resume_segments"] is True
    assert captured["adaptive_schedule"] is True
