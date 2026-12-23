"""Report help lines in ``docs/reference/cli-options.vi.md`` that are still English.

Issue #86: the Vietnamese CLI reference must read as one language. The scanner
walks every ``#### `--flag``` block, takes the help sentence (the first line
after the heading), and flags lines that contain no Vietnamese diacritics.
Flag names, code spans, and the structural ``Choices:``/``Default:`` lines are
left alone — only prose help sentences are judged.

Run via ``python tools/quality/scan_vi_cli_reference.py``; exits 1 while any
candidate remains so it can gate CI. ``--all-sections`` (default) scans the
whole file; without it only the first ``##`` parser section is judged, matching
the issue's acceptance criterion.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "docs" / "reference" / "cli-options.vi.md"

VIETNAMESE = set("ăâđêôơưĂÂĐÊÔƠƯáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ")

_HEADING = re.compile(r"^####\s+`([^`]+)`")
_STRUCTURAL = ("Choices:", "Default:", "Mặc định")


def _is_english_prose(line: str) -> bool:
    """True when a help line has letters but no Vietnamese diacritics."""
    stripped = line.strip()
    if not stripped or stripped.startswith(_STRUCTURAL):
        return False
    if not re.search(r"[A-Za-z]", stripped):
        return False
    return not any(ch in VIETNAMESE for ch in stripped)


def scan(first_section_only: bool) -> list[tuple[int, str, str]]:
    """Return ``(line_number, flag, help_text)`` for every English-looking help line."""
    lines = REFERENCE.read_text(encoding="utf-8").splitlines()
    hits: list[tuple[int, str, str]] = []
    seen_first_section = False
    for idx, line in enumerate(lines):
        if line.startswith("## "):
            if first_section_only and seen_first_section:
                break
            seen_first_section = True
            continue
        match = _HEADING.match(line)
        if not match:
            continue
        # help sentence = first non-empty line after the heading
        cursor = idx + 1
        while cursor < len(lines) and not lines[cursor].strip():
            cursor += 1
        if cursor >= len(lines):
            continue
        help_line = lines[cursor]
        if _is_english_prose(help_line):
            hits.append((cursor + 1, match.group(1), help_line.strip()))
    return hits


def main(argv: list[str]) -> int:
    first_section_only = "--first-section" in argv
    hits = scan(first_section_only)
    scope = "first parser section" if first_section_only else "whole file"
    if not hits:
        print(f"vi reference clean ({scope}): no English help lines")
        return 0
    print(f"vi reference English help lines ({scope}): {len(hits)}")
    for lineno, flag, text in hits:
        print(f"  {REFERENCE.name}:{lineno}  {flag}  —  {text}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
