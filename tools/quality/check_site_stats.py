"""Keep the published counts in the landing pages equal to the repository's own numbers.

The landing pages advertise four figures: documented CLI commands, automated tests, source
coverage, and documentation files. Three of them are derivable from the repository, so this
gate derives them and fails when a page drifts:

- **commands** — the `gft commands` catalog (`gofile_tool.cli.catalog`),
- **documentation files** — every tracked `docs/**/*.md` page (English and Vietnamese),
- **coverage** — fixed at `100` by `--cov-fail-under=100` in `tools/dev.py`.

The test total is the one figure no file records: it changes with every gate run, so it is
checked against `TEST_BADGE_TOTAL` below, updated by the same commit that lands new tests.
Every claim is read from the page markup, so a stale number fails here instead of shipping.

Run via `python tools/quality/check_site_stats.py`; exits 1 while any page disagrees.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

# Updated together with new tests; the badge, the stat counter, and the README agree.
TEST_BADGE_TOTAL = 3427
COVERAGE_PERCENT = 100

PAGES = (
    "web/src/content/docs/index.mdx",
    "web/src/content/docs/vi/index.mdx",
    "web/src/landing/index.en.mdx",
    "web/src/landing/index.vi.mdx",
    "docs/index.md",
    "docs/index.vi.md",
)

_STAT = re.compile(
    r'data-count="(?P<count>\d+)"[^>]*>[^<]*</span>'
    r'<span class="gft-stat-label">(?P<label>[^<]*)</span>'
)
_BADGE = re.compile(r"badge/tests-(?P<total>\d+)(?:%20passed)?%20%7C%20?(?P<coverage>\d+)%25")


def catalog_commands() -> int:
    """Return the number of documented CLI commands in the `gft commands` catalog."""
    from gofile_tool.cli.catalog import GROUPS

    return sum(len(commands) for commands in GROUPS.values())


def documentation_files() -> int:
    """Return the number of documentation pages tracked by git (EN and VI alike)."""
    listing = subprocess.run(
        ["git", "ls-files", "docs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sum(1 for line in listing.splitlines() if line.endswith(".md"))


def check_page(path: Path, *, commands: int, docs: int) -> list[str]:
    """Report every stat or badge on one page that disagrees with the repository."""
    issues: list[str] = []
    text = path.read_text(encoding="utf-8")
    wanted = {
        "documented CLI commands": commands,
        "lệnh CLI có tài liệu": commands,
        "automated tests": TEST_BADGE_TOTAL,
        "test tự động": TEST_BADGE_TOTAL,
        "source coverage": COVERAGE_PERCENT,
        "độ phủ mã nguồn": COVERAGE_PERCENT,
        "documentation files": docs,
        "tệp tài liệu": docs,
    }
    seen = 0
    for match in _STAT.finditer(text):
        label = match.group("label").strip()
        if label not in wanted:
            continue
        seen += 1
        actual = int(match.group("count"))
        if actual != wanted[label]:
            issues.append(f"{path}: {label!r} shows {actual}, repository has {wanted[label]}")
    if seen and seen != len(wanted) // 2:
        issues.append(f"{path}: expected {len(wanted) // 2} stat counters, found {seen}")
    for match in _BADGE.finditer(text):
        total = int(match.group("total"))
        coverage = int(match.group("coverage"))
        if total != TEST_BADGE_TOTAL:
            issues.append(f"{path}: test badge shows {total}, repository has {TEST_BADGE_TOTAL}")
        if coverage != COVERAGE_PERCENT:
            issues.append(f"{path}: coverage badge shows {coverage}%, expected {COVERAGE_PERCENT}%")
    return issues


def main() -> int:
    """Check every landing page against the derived counts; exit 1 on any mismatch."""
    commands = catalog_commands()
    docs = documentation_files()
    issues: list[str] = []
    for relative in PAGES:
        page = ROOT / relative
        if not page.exists():
            issues.append(f"{relative}: missing landing page")
            continue
        issues.extend(check_page(page, commands=commands, docs=docs))
    for issue in issues:
        print(issue)
    print(f"commands={commands} docs={docs} tests={TEST_BADGE_TOTAL} issues={issues}")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
