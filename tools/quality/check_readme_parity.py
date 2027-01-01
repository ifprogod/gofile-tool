"""Fail when ``README.md`` and ``README.vi.md`` drift apart.

The English README is the default document and the Vietnamese README is its
translation, so the two must describe the same product in the same shape. This
gate enforces four structural invariants and one content invariant:

1. the same numbered ``##`` sections, in the same order, starting at ``1``;
2. the same subsection skeleton per section (``###``/``####`` counts);
3. the same number of fenced code blocks per section;
4. the same number of table data rows per section;
5. the same numeric claims per section, ignoring locale digit grouping
   (``10,000`` equals ``10.000``) and unit spelling (``7200s`` equals ``7200 s``).

It also checks that each table of contents lists every section with an anchor
that matches the heading slug, so a renamed section cannot leave a dead link
behind. Section titles and prose are language-specific and are not compared.

Run it directly or through ``python tools/dev.py check``:

    python tools/quality/check_readme_parity.py
    python tools/quality/check_readme_parity.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PAIRS = (("README.md", "README.vi.md"),)

TOC_HEADINGS = ("## Table of contents", "## Mục lục")

# ``10,000`` and ``10.000`` are the same claim written with different grouping.
_GROUPED_THOUSANDS = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")
# A digit run not glued to an identifier such as ``alexmi256`` or ``0.2``; a
# trailing unit (``7200s``, ``10,000,000 files``) is trimmed by the match.
_NUMBER = re.compile(r"(?<![A-Za-z_.\d])(\d[\d.,]*)(?!\d)")
_SECTION = re.compile(r"^## (\d+)\. (.+)$")
_TOC_ENTRY = re.compile(r"^(\d+)\. \[(.+)\]\(#(.+)\)$")
_TABLE_SEPARATOR = re.compile(r"^\|[\s:|-]+\|$")
_FENCE = re.compile(r"^(```|~~~)")


def slugify(title: str) -> str:
    """Return the GitHub anchor slug for a heading title."""
    lowered = title.strip().lower()
    stripped = re.sub(r"[^\w\s-]", "", lowered, flags=re.UNICODE)
    return re.sub(r"\s+", "-", stripped).strip("-")


def normalize_claim(token: str) -> str:
    """Return a locale-independent form of one numeric claim."""
    return _GROUPED_THOUSANDS.sub("", token.strip(".,"))


@dataclass
class Section:
    """Structure and numeric claims of one numbered ``##`` section."""

    number: int
    title: str
    h3: int = 0
    h4: int = 0
    fences: int = 0
    table_rows: int = 0
    claims: set[str] = field(default_factory=set)


def read_sections(text: str) -> list[Section]:
    """Split Markdown into numbered sections, ignoring fenced content."""
    sections: list[Section] = []
    current: Section | None = None
    in_fence = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if _FENCE.match(line):
            in_fence = not in_fence
            if not in_fence and current is not None:
                current.fences += 1
            continue
        if in_fence:
            continue
        match = _SECTION.match(line)
        if match:
            current = Section(number=int(match.group(1)), title=match.group(2))
            sections.append(current)
            continue
        if current is None:
            continue
        if line.startswith("#### "):
            current.h4 += 1
        elif line.startswith("### "):
            current.h3 += 1
        elif line.startswith("|") and not _TABLE_SEPARATOR.match(line):
            current.table_rows += 1
        for token in _NUMBER.findall(line):
            current.claims.add(normalize_claim(token))
    return sections


def read_toc(text: str) -> list[tuple[int, str]]:
    """Return ``(number, anchor)`` pairs from the table of contents."""
    lines = text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() in TOC_HEADINGS),
        None,
    )
    if start is None:
        return []
    entries: list[tuple[int, str]] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("## "):
            break
        match = _TOC_ENTRY.match(stripped)
        if match:
            entries.append((int(match.group(1)), match.group(3)))
    return entries


def compare_preamble(name: str, text: str, sections: Sequence[Section]) -> list[str]:
    """Check that the table of contents covers every section with a live anchor."""
    problems: list[str] = []
    entries = read_toc(text)
    if not entries:
        return [f"{name}: no table of contents found"]
    if [number for number, _ in entries] != [section.number for section in sections]:
        problems.append(
            f"{name}: table of contents numbers {[n for n, _ in entries]} do not match "
            f"section numbers {[section.number for section in sections]}"
        )
        return problems
    expected = {
        section.number: slugify(f"{section.number}. {section.title}") for section in sections
    }
    for number, anchor in entries:
        if anchor != expected[number]:
            problems.append(
                f"{name}: table of contents #{number} anchor '#{anchor}' does not match "
                f"heading slug '#{expected[number]}'"
            )
    return problems


def compare_sections(english: Sequence[Section], vietnamese: Sequence[Section]) -> list[str]:
    """Compare two section lists and return human-readable problems."""
    problems: list[str] = []
    if [section.number for section in english] != [section.number for section in vietnamese]:
        problems.append(
            "section numbering differs: "
            f"README.md={[section.number for section in english]} "
            f"README.vi.md={[section.number for section in vietnamese]}"
        )
        return problems
    for left, right in zip(english, vietnamese, strict=True):
        label = f"§{left.number}"
        for attribute, name in (
            ("h3", "### count"),
            ("h4", "#### count"),
            ("fences", "code-block count"),
            ("table_rows", "table-row count"),
        ):
            left_value = getattr(left, attribute)
            right_value = getattr(right, attribute)
            if left_value != right_value:
                problems.append(
                    f"{label}: {name} differs (README.md={left_value}, README.vi.md={right_value})"
                )
        extra_english = sorted(left.claims - right.claims)
        extra_vietnamese = sorted(right.claims - left.claims)
        if extra_english or extra_vietnamese:
            problems.append(
                f"{label}: numeric claims differ (only in README.md={extra_english}, "
                f"only in README.vi.md={extra_vietnamese})"
            )
    return problems


def check_pair(english_path: Path, vietnamese_path: Path) -> list[str]:
    """Return every parity problem for one README pair."""
    english_text = english_path.read_text(encoding="utf-8")
    vietnamese_text = vietnamese_path.read_text(encoding="utf-8")
    english = read_sections(english_text)
    vietnamese = read_sections(vietnamese_text)
    problems = compare_sections(english, vietnamese)
    problems.extend(compare_preamble(english_path.name, english_text, english))
    problems.extend(compare_preamble(vietnamese_path.name, vietnamese_text, vietnamese))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point: compare every configured README pair."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="checkout root that holds the README pair (default: repository root)",
    )
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    report: dict[str, object] = {"pairs": [], "problems": []}
    problems: list[str] = []
    for english_name, vietnamese_name in DEFAULT_PAIRS:
        english_path = args.root / english_name
        vietnamese_path = args.root / vietnamese_name
        pair_problems = check_pair(english_path, vietnamese_path)
        english_sections = read_sections(english_path.read_text(encoding="utf-8"))
        vietnamese_sections = read_sections(vietnamese_path.read_text(encoding="utf-8"))
        cast_pairs = report["pairs"]
        assert isinstance(cast_pairs, list)
        cast_pairs.append(
            {
                "english": english_name,
                "vietnamese": vietnamese_name,
                "english_sections": len(english_sections),
                "vietnamese_sections": len(vietnamese_sections),
                "problems": len(pair_problems),
            }
        )
        problems.extend(pair_problems)
    report["problems"] = problems
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif problems:
        print("README parity check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "Sync both README files: same section numbers, same subsection "
            "skeleton, same code-block and table-row counts, same numbers.",
            file=sys.stderr,
        )
    else:
        print(
            "README parity check passed: structure and numeric claims match "
            "between README.md and README.vi.md."
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
