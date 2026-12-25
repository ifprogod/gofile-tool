"""Report documentation files missing their language twin (issue #131).

Every documentation page ships in two languages under one convention:

- ``X.md`` — English (the default language, matching ``README.md`` at the repo root),
- ``X.vi.md`` — Vietnamese.

The earlier second convention (``X.en.md`` + ``X.md`` as Vietnamese) was retired when the naming
pass of 2026-12-20 normalised the tree: a bare ``X.md`` is now always English and any ``.en.md``
file is reported as a naming violation, so a page can never be English in one directory and
Vietnamese in another.

Files that are English-only by design are listed in ``ALLOWLIST`` (the PyPI description inputs,
which are rendered from English only).

Run via ``python tools/quality/scan_doc_pairs.py``; exits 1 while any pair is missing or any
retired ``.en.md`` file exists, so it can gate CI.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

# English-only by design (build inputs for PyPI); no Vietnamese twin expected.
ALLOWLIST = frozenset(
    {
        "docs/PYPI_DESCRIPTION",
        "docs/PYPI_OVERVIEW",
    }
)


def _stems() -> tuple[set[str], set[str], set[str]]:
    """Return (bare ``X.md``, retired ``X.en.md``, ``X.vi.md``) stems, repo-relative."""
    bare: set[str] = set()
    en: set[str] = set()
    vi: set[str] = set()
    for path in sorted(DOCS.rglob("*.md")):
        rel = path.relative_to(ROOT).as_posix()
        name = path.name
        if name.endswith(".vi.md"):
            vi.add(rel[: -len(".vi.md")])
        elif name.endswith(".en.md"):
            en.add(rel[: -len(".en.md")])
        else:
            bare.add(rel[: -len(".md")])
    return bare, en, vi


def find_missing() -> list[str]:
    """Return one message per file lacking a complementary-language twin or using a retired name."""
    bare, en, vi = _stems()
    problems: list[str] = []
    problems.extend(
        f"{stem}.en.md — retired name (English ships as {stem}.md)" for stem in sorted(en)
    )
    problems.extend(
        f"{stem}.md — no VI twin (add {stem}.vi.md)"
        for stem in sorted(bare)
        if stem not in vi and stem not in ALLOWLIST
    )
    problems.extend(
        f"{stem}.vi.md — no EN twin (add {stem}.md)" for stem in sorted(vi) if stem not in bare
    )
    return problems


def main(argv: list[str]) -> int:
    problems = find_missing()
    if problems:
        for line in problems:
            print(f"docs pair missing: {line}")
        return 1
    print("docs pair parity OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
