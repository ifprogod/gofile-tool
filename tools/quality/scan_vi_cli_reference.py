"""Report help lines in ``docs/reference/cli-options.vi.md`` that are not real Vietnamese help.

Issue #86: the Vietnamese CLI reference must read as one language. The scanner
walks every ``#### `--flag``` block, takes the help sentence (the first line
after the heading), and flags two kinds of row:

- **still English** — a sentence with letters but no Vietnamese diacritics,
- **placeholder** — a flag whose sentence is the positional-argument wording
  (``Tham số vị trí.``), which is what a translator sees for a positional
  argument and must never be what an option row says.

Flag names, code spans, and the structural ``Choices:``/``Default:`` lines are
left alone — only prose help sentences are judged.

A second scan reads the catalogue those sentences come from
(``tools/quality/cli_help_vi.json``) and holds every translation to its English
source: a ``--flag`` named in the English help must be named in the Vietnamese
one, and every number must survive, because a translation that drops ``0600`` or
``--export-token`` describes a different option than the one the user is reading
about. Numbers are compared after the same locale normalisation the documentation
parity gate uses.

Run via ``python tools/quality/scan_vi_cli_reference.py``; exits 1 while any
candidate remains so it can gate CI. ``--all-sections`` (default) scans the
whole file; without it only the first ``##`` parser section is judged, matching
the issue's acceptance criterion.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "docs" / "reference" / "cli-options.vi.md"

VIETNAMESE = set("ăâđêôơưĂÂĐÊÔƠƯáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ")

#: Vietnamese for "Positional argument." — correct for a positional argument, never for an option.
PLACEHOLDER = "Tham số vị trí."

CATALOGUE = ROOT / "tools" / "quality" / "cli_help_vi.json"

_HEADING = re.compile(r"^####\s+`([^`]+)`")
_FLAG = re.compile(r"--[a-z0-9][a-z0-9-]*")
_NUMBER = re.compile(r"(?<![A-Za-z_.\d])(\d[\d.,]*)(?!\d)")
_DECIMAL = re.compile(r"(?<=\d)[.,](?=\d{1,2}(?!\d))")
_GROUP = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")
_STRUCTURAL = ("Choices:", "Default:", "Mặc định")


def _is_english_prose(line: str) -> bool:
    """True when a help line has letters but no Vietnamese diacritics."""
    stripped = line.strip()
    if not stripped or stripped.startswith(_STRUCTURAL):
        return False
    if not re.search(r"[A-Za-z]", stripped):
        return False
    return not any(ch in VIETNAMESE for ch in stripped)


def _help_sentences(path: Path, first_section_only: bool) -> list[tuple[int, str, str]]:
    """Return ``(line_number, flag, help_text)`` for every ``####`` help sentence."""
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: list[tuple[int, str, str]] = []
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
        blocks.append((cursor + 1, match.group(1), lines[cursor].strip()))
    return blocks


def scan(first_section_only: bool, path: Path | None = None) -> list[tuple[int, str, str]]:
    """Return ``(line_number, flag, help_text)`` for every English-looking help line."""
    return [
        (lineno, flag, text)
        for lineno, flag, text in _help_sentences(path or REFERENCE, first_section_only)
        if _is_english_prose(text)
    ]


def scan_placeholders(
    first_section_only: bool, path: Path | None = None
) -> list[tuple[int, str, str]]:
    """Return ``(line_number, flag, help_text)`` for every option stuck on the placeholder."""
    return [
        (lineno, flag, text)
        for lineno, flag, text in _help_sentences(path or REFERENCE, first_section_only)
        if flag.startswith("-") and text == PLACEHOLDER
    ]


def normalize_number(token: str) -> str:
    """Return a number without its locale grouping or decimal separator."""
    text = _DECIMAL.sub(".", token.strip(".,"))
    return _GROUP.sub("", text)


def scan_catalogue(path: Path | None = None) -> list[str]:
    """Return one problem per translation whose flags or numbers differ from the English.

    The comparison is symmetric: a translation may neither drop a flag or a number the
    English help states, nor introduce one it does not — both tell the reader that the
    option behaves differently depending on the language.
    """
    source = path or CATALOGUE
    catalogue = json.loads(source.read_text(encoding="utf-8"))
    problems: list[str] = []
    for english, vietnamese in catalogue["help"].items():
        problem = _catalogue_problem(source, english, vietnamese)
        if problem:
            problems.append(problem)
    return problems


def _catalogue_problem(source: Path, english: str, vietnamese: str) -> str:
    """Return the flag and number differences of one help entry, or an empty string."""
    english_flags, vietnamese_flags = set(_FLAG.findall(english)), set(_FLAG.findall(vietnamese))
    english_numbers = {normalize_number(token) for token in _NUMBER.findall(english)}
    vietnamese_numbers = {normalize_number(token) for token in _NUMBER.findall(vietnamese)}
    lost_flags = sorted(english_flags - vietnamese_flags)
    added_flags = sorted(vietnamese_flags - english_flags)
    lost_numbers = sorted(english_numbers - vietnamese_numbers)
    added_numbers = sorted(vietnamese_numbers - english_numbers)
    if not (lost_flags or added_flags or lost_numbers or added_numbers):
        return ""
    return (
        f"  {source.name}  {english!r} -> {vietnamese!r}"
        f"  (flags lost={lost_flags} added={added_flags}, "
        f"numbers lost={lost_numbers} added={added_numbers})"
    )


def main(argv: list[str]) -> int:
    """Report both scans and exit 1 while either one still finds a row."""
    first_section_only = "--first-section" in argv
    scope = "first parser section" if first_section_only else "whole file"
    english = scan(first_section_only)
    placeholders = scan_placeholders(first_section_only)
    lost = scan_catalogue()
    if not english and not placeholders and not lost:
        print(
            f"vi reference clean ({scope}): no English help lines, no placeholder options, "
            "every translation states the same flags and numbers as its English source"
        )
        return 0
    if english:
        print(f"vi reference English help lines ({scope}): {len(english)}")
        for lineno, flag, text in english:
            print(f"  {REFERENCE.name}:{lineno}  {flag}  —  {text}")
    if placeholders:
        print(f"vi reference placeholder option help ({scope}): {len(placeholders)}")
        for lineno, flag, text in placeholders:
            print(f"  {REFERENCE.name}:{lineno}  {flag}  —  {text}")
    if lost:
        print(f"vi help translations whose flags or numbers differ: {len(lost)}")
        for problem in lost:
            print(problem)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
