"""The README parity gate must catch drift and stay wired into the check path."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.dev import TASKS
from tools.quality.check_readme_parity import (
    check_pair,
    compare_preamble,
    compare_sections,
    main,
    normalize_claim,
    read_sections,
    read_toc,
    slugify,
)

ROOT = Path(__file__).resolve().parents[3]

MATCHING = """# Project

## Table of contents

1. [Alpha](#1-alpha)
2. [Beta](#2-beta)

---

## 1. Alpha

### Sub

Run `1,024` files.

```bash
echo hi
```

| A | B |
|---|---|
| 1 | 2 |

## 2. Beta

Plain text with `344` modules.
"""

MATCHING_VI = """# Dự án

## Mục lục

1. [Alpha](#1-alpha)
2. [Beta](#2-beta)

---

## 1. Alpha

### Phụ

Chạy `1.024` tệp.

```bash
echo hi
```

| A | B |
|---|---|
| 1 | 2 |

## 2. Beta

Văn bản với `344` mô-đun.
"""


def _write_pair(tmp_path: Path, english: str, vietnamese: str) -> tuple[Path, Path]:
    english_path = tmp_path / "README.md"
    vietnamese_path = tmp_path / "README.vi.md"
    english_path.write_text(english, encoding="utf-8")
    vietnamese_path.write_text(vietnamese, encoding="utf-8")
    return english_path, vietnamese_path


def test_slugify_matches_github_anchors_for_both_languages() -> None:
    assert slugify("15. JSON, exit codes, language (i18n), agents") == (
        "15-json-exit-codes-language-i18n-agents"
    )
    assert slugify("26. Bản đồ tài liệu và quy trình nâng cấp") == (
        "26-bản-đồ-tài-liệu-và-quy-trình-nâng-cấp"
    )
    assert slugify("31. Development history `0.2.3`–`0.2.4`") == ("31-development-history-023024")


def test_units_are_trimmed_by_the_claim_extractor() -> None:
    (section,) = read_sections("## 1. Alpha\n`--deadline 7200s` and `300 s`\n")
    assert section.claims == {"7200", "300"}


def test_number_claims_ignore_locale_grouping_only() -> None:
    assert normalize_claim("3,687") == normalize_claim("3.687") == "3687"
    assert normalize_claim("10,000,000") == normalize_claim("10.000.000") == "10000000"
    assert normalize_claim("0.2.8") == "0.2.8"


def test_read_sections_ignores_fenced_markdown_and_counts_structure() -> None:
    text = (
        "## 1. Alpha\n"
        "```bash\n"
        "## 9. Not a section\n"
        "```\n"
        "### One\n"
        "#### Deep\n"
        "### Two\n"
        "| a | b |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
    )
    (section,) = read_sections(text)
    assert section.number == 1
    assert section.h3 == 2
    assert section.h4 == 1
    assert section.fences == 1
    assert section.table_rows == 2
    assert "9" not in section.claims


def test_matching_pair_has_no_problems(tmp_path: Path) -> None:
    english, vietnamese = _write_pair(tmp_path, MATCHING, MATCHING_VI)
    assert check_pair(english, vietnamese) == []


def test_numbering_difference_is_reported(tmp_path: Path) -> None:
    broken = MATCHING_VI.replace("## 2. Beta", "## 3. Beta")
    english, vietnamese = _write_pair(tmp_path, MATCHING, broken)
    problems = check_pair(english, vietnamese)
    assert any("section numbering differs" in problem for problem in problems)


def test_structure_and_claim_differences_are_reported(tmp_path: Path) -> None:
    broken = (
        MATCHING_VI.replace("```bash\necho hi\n```\n", "")
        .replace("| A | B |\n", "")
        .replace("`344`", "`343`")
    )
    english, vietnamese = _write_pair(tmp_path, MATCHING, broken)
    problems = check_pair(english, vietnamese)
    assert any("code-block count" in problem for problem in problems)
    assert any("table-row count" in problem for problem in problems)
    assert any("numeric claims differ" in problem for problem in problems)


def test_subsection_difference_is_reported() -> None:
    english = read_sections("## 1. Alpha\n### One\n### Two\n")
    vietnamese = read_sections("## 1. Alpha\n### Một\n")
    problems = compare_sections(english, vietnamese)
    assert problems == ["§1: ### count differs (README.md=2, README.vi.md=1)"]


def test_localised_grouping_is_not_a_claim_difference() -> None:
    english = read_sections("## 1. Alpha\n`3,687` tests\n")
    vietnamese = read_sections("## 1. Alpha\n`3.687` bài test\n")
    assert compare_sections(english, vietnamese) == []


def test_missing_table_of_contents_is_reported() -> None:
    sections = read_sections(MATCHING)
    problems = compare_preamble("README.md", "## 1. Alpha\n", sections)
    assert any("no table of contents" in problem for problem in problems)


def test_stale_anchor_is_reported() -> None:
    text = MATCHING.replace("(#2-beta)", "(#2-old-title)")
    sections = read_sections(text)
    problems = compare_preamble("README.md", text, sections)
    assert any("does not match heading slug" in problem for problem in problems)


def test_partial_table_of_contents_is_reported() -> None:
    text = MATCHING.replace("2. [Beta](#2-beta)\n", "")
    sections = read_sections(text)
    problems = compare_preamble("README.md", text, sections)
    assert any("do not match section numbers" in problem for problem in problems)


def test_toc_reading_stops_at_the_first_heading() -> None:
    assert read_toc(MATCHING) == [(1, "1-alpha"), (2, "2-beta")]


def test_main_returns_zero_for_a_matching_checkout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_pair(tmp_path, MATCHING, MATCHING_VI)
    assert main(["--root", str(tmp_path)]) == 0
    assert "parity check passed" in capsys.readouterr().out


def test_main_returns_one_with_stderr_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_pair(tmp_path, MATCHING, MATCHING_VI.replace("`344`", "`3.687`"))
    assert main(["--root", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "parity check failed" in captured.err
    assert "§2: numeric claims differ" in captured.err


def test_main_json_report_lists_pairs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json

    _write_pair(tmp_path, MATCHING, MATCHING_VI)
    assert main(["--root", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["problems"] == []
    assert report["pairs"][0]["english_sections"] == 2
    assert report["pairs"][0]["vietnamese_sections"] == 2


def test_gate_runs_inside_the_standard_docs_task() -> None:
    commands = TASKS["docs"]
    assert ("tools/quality/check_readme_parity.py",) in commands


def test_repository_readmes_are_in_parity() -> None:
    assert check_pair(ROOT / "README.md", ROOT / "README.vi.md") == []
