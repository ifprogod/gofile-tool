"""Report documentation files missing their language twin (issue #131).

The docs tree pairs English and Vietnamese under two conventions:

- ``X.md`` (English) + ``X.vi.md`` (Vietnamese) — the standard layout, and
- ``X.en.md`` (English) + ``X.md`` (Vietnamese) — the root-level exception
  used by ``docs/README``, ``docs/ROADMAP`` and ``docs/ecosystem/gofile-projects``.

Every file must have at least one twin under the complementary naming; files
that are English-only by design are listed in ``ALLOWLIST`` (the PyPI
description inputs, which are rendered from English only).

Run via ``python tools/quality/scan_doc_pairs.py``; exits 1 while any pair is
missing so it can gate CI.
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
    """Return (bare ``X.md``, ``X.en.md``, ``X.vi.md``) stems, repo-relative."""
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
    """Return one message per file lacking a complementary-language twin."""
    bare, en, vi = _stems()
    missing: list[str] = []
    missing.extend(
        f"{stem}.vi.md — no EN twin ({stem}.md / {stem}.en.md)"
        for stem in sorted(vi)
        if stem not in bare and stem not in en
    )
    missing.extend(
        f"{stem}.en.md — no VI twin ({stem}.vi.md / {stem}.md)"
        for stem in sorted(en)
        if stem not in bare and stem not in vi
    )
    missing.extend(
        f"{stem}.md — no language twin (add {stem}.vi.md / {stem}.en.md)"
        for stem in sorted(bare)
        if stem not in vi and stem not in en and stem not in ALLOWLIST
    )
    return missing


def main(argv: list[str]) -> int:
    missing = find_missing()
    if missing:
        for line in missing:
            print(f"docs pair missing: {line}")
        return 1
    print("docs pair parity OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
