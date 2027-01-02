"""Fail when a documentation pair disagrees with itself.

Every page ships twice: ``X.md`` in English and ``X.vi.md`` in Vietnamese. A
translation may phrase things differently, but it must never describe a
different product, so this gate compares what both files *claim*.

Every pair is compared on three levels, because a translation may rephrase but
never reshape:

* **Skeleton.** The two files must carry the same sequence of heading levels,
  the same number of fenced code blocks, the same number of table data rows, and
  the same number of list items. A section that exists in one language and not
  the other changes that sequence, and prose that was turned into a bulleted list
  changes the last count.
* **Sections.** Each ``##`` section is compared on its own: the same
  ``###``/``####`` count, the same code-block, table-row and list-item counts,
  the same numeric claims, the same sequence of blocks — headings, code blocks,
  tables and lists, with runs collapsed and prose ignored — and the same
  identifiers marked up as code. Numbered files are matched by
  their section number, and a file without numbers by position, so a section
  that exists in one language and not the other is caught either way. A figure
  that drifts out of section 20 into section 21 is a problem even when the
  file-level figure sets still agree.
* **Numbers.** Whatever sits before the first ``##`` heading is compared as a
  whole; a page with no headings at all is compared as a whole throughout.

**Identifiers.** A section must mark up the same things as code: a ``--flag``, a
``SCREAMING_CASE`` constant, a word shouted in full caps (``HEAD``, ``CONNECT``,
``CHANGELOG``, a ``TARGET`` placeholder), a dotted key such as ``error.code``, a
file name, or a single-word command such as ``gft dedup``. Prose and example sentences are out
of scope — a translation may rephrase a sentence, but not a flag, and an
identifier that renders as code on one page and as plain text on the other is a
difference the reader sees.

The README pair additionally checks its table of contents: every numbered
section must be listed, with an anchor that matches the heading slug, so a
renamed section cannot leave a dead link behind.

Numeric comparison normalises the two ways the same claim is written in the two
locales before comparing: digit grouping (``10,000`` == ``10.000``) and the
decimal separator (``2.0`` == ``2,0``). Numbers inside fenced code blocks are
samples, not claims, and are ignored. Everything else must agree exactly, so a
stale figure in one language fails here instead of shipping.

Both scopes also compare the **example commands**: every line that starts with
``gft`` (after stripping a leading ``VAR=...`` assignment and any trailing
comment) must appear in both files. Comments and prose are translated, the
command itself is not — a reader who follows the English example and the
Vietnamese example must run the same thing.

Missing twins are not this gate's job: ``tools/quality/scan_doc_pairs.py``
reports those.

    python tools/quality/check_doc_parity.py
    python tools/quality/check_doc_parity.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STRUCTURED_PAIRS = (("README.md", "README.vi.md"),)
DOCS = "docs"
TOC_HEADINGS = ("## Table of contents", "## Mục lục")

_SEPARATOR_DECIMAL = re.compile(r"(?<=\d)[.,](?=\d{1,2}(?!\d))")
_SEPARATOR_GROUP = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")
# A digit run not glued to an identifier such as ``alexmi256``; a trailing unit
# (``7200s``, ``10,000,000 files``) is trimmed by the lookahead.
_NUMBER = re.compile(r"(?<![A-Za-z_.\d])(\d[\d.,]*)(?!\d)")
_SECTION = re.compile(r"^## (\d+)\. (.+)$")
_TOC_ENTRY = re.compile(r"^(\d+)\. \[(.+)\]\(#(.+)\)$")
_TABLE_SEPARATOR = re.compile(r"^\|[\s:|-]+\|$")
_HEADING = re.compile(r"^(#{1,6}) ")
_BULLET = re.compile(r"^\s*[-*] ")
_FENCE = re.compile(r"^(```|~~~)")


def slugify(title: str) -> str:
    """Return the GitHub anchor slug for a heading title."""
    lowered = title.strip().lower()
    stripped = re.sub(r"[^\w\s-]", "", lowered, flags=re.UNICODE)
    return re.sub(r"\s+", "-", stripped).strip("-")


def normalize_claim(token: str) -> str:
    """Return the locale-independent form of one numeric claim."""
    text = token.strip(".,")
    text = _SEPARATOR_DECIMAL.sub(".", text)
    return _SEPARATOR_GROUP.sub("", text)


def read_claims(text: str) -> set[str]:
    """Return every numeric claim outside fenced code blocks."""
    claims: set[str] = set()
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        claims.update(normalize_claim(token) for token in _NUMBER.findall(line))
    return claims


def read_preamble_claims(text: str) -> set[str]:
    """Return numeric claims from before the first numbered ``##`` section."""
    preamble: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("## "):
            break
        preamble.append("" if in_fence else line)
    return read_claims("\n".join(preamble))


_COMMAND_PREFIX = re.compile(r"^(?:[A-Z_][A-Z0-9_]*=\S+\s+)+")


def read_commands(text: str) -> set[str]:
    """Return every example ``gft`` command, without indentation or comments."""
    commands: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip().split("#", 1)[0].strip().rstrip("\\").strip()
        line = _COMMAND_PREFIX.sub("", line)
        if line.startswith("gft"):
            commands.add(re.sub(r"\s+", " ", line))
    return commands


_SPAN = re.compile(r"`([^`\n]+)`")
_FLAG_SPAN = re.compile(r"--?[A-Za-z0-9][\w-]*")
_CONSTANT_SPAN = re.compile(r"[A-Z][A-Z0-9]*_[A-Z0-9_]+")
#: A word shouted in full caps — an HTTP method, a file name, a placeholder the CLI prints.
_SHOUTED_SPAN = re.compile(r"[A-Z][A-Z0-9]{1,15}")
_KEY_SPAN = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
_FILE_SPAN = re.compile(
    r"[a-z0-9_.-]+\.(?:md|json|toml|py|sh|txt|csv|log|sqlite3?|gftenc\d*|gftseg|part)"
)
_COMMAND_SPAN = re.compile(r"gft [a-z][a-z0-9-]*")


def read_identifiers(line: str) -> set[str]:
    """Return the identifiers a line marks up as code.

    Only spans that name something concrete count — a flag, a single-word command,
    a ``SCREAMING_CASE`` constant, a dotted key, a file name, or a word shouted in
    full caps such as ``HEAD``, ``CONNECT``, ``CHANGELOG`` or the ``TARGET``
    placeholder the CLI prints. Translated prose and example sentences stay out of
    scope, so the comparison stays about facts.
    """
    found: set[str] = set()
    for raw in _SPAN.findall(line):
        token = raw.strip()
        if not 2 <= len(token) <= 80:
            continue
        if (
            _FLAG_SPAN.fullmatch(token)
            or _CONSTANT_SPAN.fullmatch(token)
            or _SHOUTED_SPAN.fullmatch(token)
            or _KEY_SPAN.fullmatch(token)
            or _FILE_SPAN.fullmatch(token)
            or _COMMAND_SPAN.fullmatch(token)
        ):
            found.add(token)
    return found


@dataclass(frozen=True)
class Skeleton:
    """Whole-file shape of one document: what a translation may not change."""

    levels: tuple[int, ...]
    fences: int
    table_rows: int
    bullets: int

    def counted(self) -> tuple[tuple[str, int], ...]:
        """Return the scalar counters that must agree, fenced content excluded."""
        return (
            ("code-block count", self.fences),
            ("table-row count", self.table_rows),
            ("list-item count", self.bullets),
        )


def read_skeleton(text: str) -> Skeleton:
    """Return the heading sequence and block counters of a document."""
    levels: list[int] = []
    fences = 0
    table_rows = 0
    bullets = 0
    in_fence = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if _FENCE.match(line):
            in_fence = not in_fence
            if not in_fence:
                fences += 1
            continue
        if in_fence:
            continue
        heading = _HEADING.match(line)
        if heading:
            levels.append(len(heading.group(1)))
        elif line.startswith("|"):
            if not _TABLE_SEPARATOR.match(line):
                table_rows += 1
        elif _BULLET.match(line):
            bullets += 1
    return Skeleton(tuple(levels), fences, table_rows, bullets)


def compare_skeletons(name: str, english: Skeleton, vietnamese: Skeleton) -> list[str]:
    """Return one problem per structural difference between two skeletons."""
    problems: list[str] = []
    if english.levels != vietnamese.levels:
        problems.append(
            f"{name}: heading levels differ "
            f"(English='{''.join(map(str, english.levels))}', "
            f"Vietnamese='{''.join(map(str, vietnamese.levels))}')"
        )
    for label, english_value in english.counted():
        vietnamese_value = dict(vietnamese.counted())[label]
        if english_value != vietnamese_value:
            problems.append(
                f"{name}: {label} differs (English={english_value}, Vietnamese={vietnamese_value})"
            )
    return problems


@dataclass
class Section:
    """Structure and numeric claims of one numbered ``##`` section."""

    number: int
    title: str
    h3: int = 0
    h4: int = 0
    fences: int = 0
    table_rows: int = 0
    bullets: int = 0
    claims: set[str] = field(default_factory=set)
    #: Sequence of the section's structural blocks in reading order — headings, code
    #: blocks, tables and lists, with runs of the same kind collapsed. Prose is left
    #: out: where a paragraph breaks a list is a translation choice, the order of the
    #: blocks around it is not. A row of a table extends the table it belongs to.
    order: list[str] = field(default_factory=list)
    #: Code spans that name something the product has: a flag, a command, an
    #: environment variable, a dotted key or a file name. A translation may translate
    #: prose; it must still mark up the same identifiers, or the two pages tell a
    #: reader that different things exist.
    identifiers: set[str] = field(default_factory=set)

    def _mark(self, kind: str) -> None:
        """Append a block kind unless it extends the block already recorded."""
        if not self.order or self.order[-1] != kind:
            self.order.append(kind)

    def close_fence(self) -> None:
        """Record a fenced code block that just ended."""
        self.fences += 1
        self._mark("code")

    def consume(self, line: str) -> None:
        """Count one body line: headings, tables, list items and numeric claims."""
        if line.startswith("#### "):
            self.h4 += 1
            self._mark("h4")
        elif line.startswith("### "):
            self.h3 += 1
            self._mark("h3")
        elif line.startswith("|") and not _TABLE_SEPARATOR.match(line):
            self.table_rows += 1
            self._mark("table")
        elif _BULLET.match(line):
            self.bullets += 1
            self._mark("list")
        self.claims.update(normalize_claim(token) for token in _NUMBER.findall(line))
        self.identifiers.update(read_identifiers(line))


def _numbered_heading(line: str) -> tuple[int, str] | None:
    """Return ``(number, title)`` for a ``## 12. Title`` heading."""
    match = _SECTION.match(line)
    return (int(match.group(1)), match.group(2)) if match else None


def read_sections(text: str) -> list[Section]:
    """Split Markdown into numbered ``## 12. Title`` sections."""
    return _read_sections(text, _numbered_heading)


def read_plain_sections(text: str) -> list[Section]:
    """Split Markdown into ``##`` sections numbered by their position."""
    position = count(1)

    def ordinal_heading(line: str) -> tuple[int, str] | None:
        if not line.startswith("## "):
            return None
        return (next(position), line[3:].strip())

    return _read_sections(text, ordinal_heading)


def _read_sections(text: str, heading: Callable[[str], tuple[int, str] | None]) -> list[Section]:
    """Walk Markdown once, folding every body line into the section it belongs to."""
    sections: list[Section] = []
    current: Section | None = None
    in_fence = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if _FENCE.match(line):
            in_fence = not in_fence
            if not in_fence and current is not None:
                current.close_fence()
            continue
        if in_fence:
            continue
        found = heading(line)
        if found is not None:
            number, title = found
            current = Section(number=number, title=title)
            sections.append(current)
            continue
        if current is not None:
            current.consume(line)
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


def compare_claims(name: str, english: set[str], vietnamese: set[str]) -> list[str]:
    """Return one problem when the two claim sets differ."""
    only_english = sorted(english - vietnamese)
    only_vietnamese = sorted(vietnamese - english)
    if not only_english and not only_vietnamese:
        return []
    return [
        f"{name}: numeric claims differ (only in the English file={only_english}, "
        f"only in the Vietnamese file={only_vietnamese})"
    ]


def compare_identifiers(name: str, english: set[str], vietnamese: set[str]) -> list[str]:
    """Return one problem when the two sections mark up different identifiers."""
    only_english = sorted(english - vietnamese)
    only_vietnamese = sorted(vietnamese - english)
    if not only_english and not only_vietnamese:
        return []
    return [
        f"{name}: identifiers differ (only in the English file={only_english}, "
        f"only in the Vietnamese file={only_vietnamese})"
    ]


def compare_commands(name: str, english: str, vietnamese: str) -> list[str]:
    """Return one problem when the two files do not run the same examples."""
    only_english = sorted(read_commands(english) - read_commands(vietnamese))
    only_vietnamese = sorted(read_commands(vietnamese) - read_commands(english))
    if not only_english and not only_vietnamese:
        return []
    return [
        f"{name}: example commands differ (only in the English file={only_english}, "
        f"only in the Vietnamese file={only_vietnamese})"
    ]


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


def read_order(section: Section) -> str:
    """Return the section's block sequence as one string."""
    return "→".join(section.order)


def compare_sections(
    english: Sequence[Section], vietnamese: Sequence[Section], *, label: str = "§"
) -> list[str]:
    """Compare the two section lists and return human-readable problems."""
    problems: list[str] = []
    if [section.number for section in english] != [section.number for section in vietnamese]:
        problems.append(
            "section numbering differs: "
            f"English={[section.number for section in english]} "
            f"Vietnamese={[section.number for section in vietnamese]}"
        )
        return problems
    for left, right in zip(english, vietnamese, strict=True):
        number = f"{label}{left.number}"
        for attribute, name in (
            ("h3", "### count"),
            ("h4", "#### count"),
            ("fences", "code-block count"),
            ("table_rows", "table-row count"),
            ("bullets", "list-item count"),
        ):
            left_value = getattr(left, attribute)
            right_value = getattr(right, attribute)
            if left_value != right_value:
                problems.append(
                    f"{number}: {name} differs (English={left_value}, Vietnamese={right_value})"
                )
        if left.order != right.order:
            problems.append(
                f"{number}: block order differs "
                f"(English='{read_order(left)}', Vietnamese='{read_order(right)}')"
            )
        problems.extend(compare_identifiers(number, left.identifiers, right.identifiers))
        problems.extend(compare_claims(number, left.claims, right.claims))
    return problems


def compare_numbers(
    name: str,
    english: str,
    vietnamese: str,
    english_sections: Sequence[Section],
    vietnamese_sections: Sequence[Section],
) -> list[str]:
    """Compare every numeric claim, per section when the files are numbered."""
    if not english_sections and not vietnamese_sections:
        return compare_claims(name, read_claims(english), read_claims(vietnamese))
    problems = compare_claims(
        f"{name} (before the first section)",
        read_preamble_claims(english),
        read_preamble_claims(vietnamese),
    )
    return problems


def section_pair(english: str, vietnamese: str) -> tuple[list[Section], list[Section], str]:
    """Cut both files into sections: by number when numbered, else by position."""
    numbered_english = read_sections(english)
    numbered_vietnamese = read_sections(vietnamese)
    if numbered_english or numbered_vietnamese:
        return numbered_english, numbered_vietnamese, "§"
    return read_plain_sections(english), read_plain_sections(vietnamese), "## "


def check_text_pair(
    english_name: str,
    vietnamese_name: str,
    english: str,
    vietnamese: str,
    *,
    table_of_contents: bool = False,
) -> list[str]:
    """Compare one documentation pair for skeleton, sections, numbers and examples."""
    name = f"{english_name} / {vietnamese_name}"
    english_sections, vietnamese_sections, label = section_pair(english, vietnamese)
    problems = compare_skeletons(name, read_skeleton(english), read_skeleton(vietnamese))
    problems.extend(
        compare_numbers(name, english, vietnamese, english_sections, vietnamese_sections)
    )
    problems.extend(compare_sections(english_sections, vietnamese_sections, label=label))
    if table_of_contents:
        problems.extend(compare_preamble(english_name, english, english_sections))
        problems.extend(compare_preamble(vietnamese_name, vietnamese, vietnamese_sections))
    problems.extend(compare_commands(name, english, vietnamese))
    return problems


def discover_pairs(root: Path) -> list[tuple[Path, Path, bool]]:
    """Return ``(english, vietnamese, structured)`` for every documentation pair."""
    pairs: list[tuple[Path, Path, bool]] = []
    for english_name, vietnamese_name in STRUCTURED_PAIRS:
        pairs.append((root / english_name, root / vietnamese_name, True))
    for vietnamese_path in sorted((root / DOCS).rglob("*.vi.md")):
        english_path = vietnamese_path.with_name(vietnamese_path.name[: -len(".vi.md")] + ".md")
        if english_path.is_file():
            pairs.append((english_path, vietnamese_path, False))
    return pairs


def check_pair(english: Path, vietnamese: Path, *, structured: bool = False) -> list[str]:
    """Return every parity problem for one pair."""
    english_text = english.read_text(encoding="utf-8")
    vietnamese_text = vietnamese.read_text(encoding="utf-8")
    return check_text_pair(
        english.name,
        vietnamese.name,
        english_text,
        vietnamese_text,
        table_of_contents=structured,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point: compare every documentation pair in the checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="checkout root that holds the documentation pairs (default: repository root)",
    )
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    problems: list[str] = []
    entries: list[dict[str, object]] = []
    for english, vietnamese, structured in discover_pairs(args.root):
        pair_problems = check_pair(english, vietnamese, structured=structured)
        problems.extend(pair_problems)
        entries.append(
            {
                "english": english.relative_to(args.root).as_posix(),
                "vietnamese": vietnamese.relative_to(args.root).as_posix(),
                "scope": "structure+numbers+toc" if structured else "structure+numbers",
                "problems": len(pair_problems),
            }
        )
    report = {"pairs": entries, "problems": problems}
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif problems:
        print("documentation parity check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "Sync both files of the pair: same heading sequence, section numbers, "
            "code-block, table-row and list-item counts, the same numbers, and the "
            "same example commands.",
            file=sys.stderr,
        )
    else:
        print(
            f"documentation parity check passed: {len(entries)} pairs agree on structure, "
            "numbers and example commands (the README pair also on its table of contents)."
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
