"""The documentation parity gate must catch drift and stay wired into the check path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.dev import TASKS
from tools.quality.check_doc_parity import (
    check_pair,
    compare_claims,
    compare_commands,
    compare_identifiers,
    compare_preamble,
    compare_sections,
    compare_skeletons,
    discover_pairs,
    main,
    normalize_claim,
    read_claims,
    read_commands,
    read_identifiers,
    read_order,
    read_plain_sections,
    read_preamble_claims,
    read_sections,
    read_skeleton,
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

Run `1,024` files at `2.0` MiB/s.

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

Chạy `1.024` tệp với `2,0` MiB/s.

```bash
echo hi
```

| A | B |
|---|---|
| 1 | 2 |

## 2. Beta

Văn bản với `344` mô-đun.
"""

GUIDE_EN = "# Guide\n\nQuota is `100 GB / 30 days` for free accounts.\n"
GUIDE_VI = "# Hướng dẫn\n\nHạn mức là `100 GB / 30 ngày` cho tài khoản miễn phí.\n"


def _write_pair(root: Path, english: str, vietnamese: str, stem: str = "README") -> None:
    (root / f"{stem}.md").write_text(english, encoding="utf-8")
    (root / f"{stem}.vi.md").write_text(vietnamese, encoding="utf-8")


def test_slugify_matches_github_anchors_for_both_languages() -> None:
    assert slugify("15. JSON, exit codes, language (i18n), agents") == (
        "15-json-exit-codes-language-i18n-agents"
    )
    assert slugify("26. Bản đồ tài liệu và quy trình nâng cấp") == (
        "26-bản-đồ-tài-liệu-và-quy-trình-nâng-cấp"
    )
    assert slugify("31. Development history `0.2.3`–`0.2.4`") == ("31-development-history-023024")


def test_number_claims_ignore_locale_grouping_and_decimal_separator() -> None:
    assert normalize_claim("3,687") == normalize_claim("3.687") == "3687"
    assert normalize_claim("10,000,000") == normalize_claim("10.000.000") == "10000000"
    assert normalize_claim("2.0") == normalize_claim("2,0") == "2.0"
    assert normalize_claim("97,3") == normalize_claim("97.3") == "97.3"
    assert normalize_claim("0.2.8") == "0.2.8"


def test_units_are_trimmed_by_the_claim_extractor() -> None:
    (section,) = read_sections("## 1. Alpha\n`--deadline 7200s` and `300 s`\n")
    assert section.claims == {"7200", "300"}


def test_read_claims_ignores_fenced_samples_and_identifiers() -> None:
    text = "Text `2,0` and `10,000`\n```bash\ngft --workers 1..1024\n```\nname alx7 here\n"
    assert read_claims(text) == {"2.0", "10000"}


def test_read_skeleton_counts_headings_blocks_rows_and_items() -> None:
    text = (
        "# Title\n"
        "## 1. Alpha\n"
        "```bash\n"
        "gft version\n"
        "```\n"
        "### Sub\n"
        "- one\n"
        "* two\n"
        "| a | b |\n"
        "|---|---|\n"
    )
    skeleton = read_skeleton(text)
    assert skeleton.levels == (1, 2, 3)
    assert skeleton.fences == 1
    assert skeleton.table_rows == 1
    assert skeleton.bullets == 2


def test_a_missing_section_changes_the_heading_sequence() -> None:
    english = read_skeleton("## 1. Alpha\n### One\n## 2. Beta\n")
    vietnamese = read_skeleton("## 1. Alpha\n## 2. Beta\n")
    problems = compare_skeletons("a.md / a.vi.md", english, vietnamese)
    assert problems == ["a.md / a.vi.md: heading levels differ (English='232', Vietnamese='22')"]


def test_prose_turned_into_a_list_is_reported() -> None:
    english = read_skeleton("## 1. Alpha\nPlain sentence.\n## 2. Beta\n")
    vietnamese = read_skeleton("## 1. Alpha\n- Bullet one\n- Bullet two\n## 2. Beta\n")
    problems = compare_skeletons("a.md / a.vi.md", english, vietnamese)
    assert problems == ["a.md / a.vi.md: list-item count differs (English=0, Vietnamese=2)"]


def test_a_section_that_drops_its_list_items_is_reported() -> None:
    english = read_sections("## 1. Alpha\n- one\n- two\n")
    vietnamese = read_sections("## 1. Alpha\n- một\n")
    assert compare_sections(english, vietnamese) == [
        "§1: list-item count differs (English=2, Vietnamese=1)"
    ]


def test_plain_sections_are_numbered_by_position() -> None:
    sections = read_plain_sections("# Title\n## Guides\n- one\n## Reference\n| a | b |\n")
    assert [section.number for section in sections] == [1, 2]
    assert [section.title for section in sections] == ["Guides", "Reference"]
    assert [section.bullets for section in sections] == [1, 0]


def test_block_order_difference_is_reported() -> None:
    english = read_plain_sections("## Setup\n```bash\ngft version\n```\n| a | b |\n")
    vietnamese = read_plain_sections("## Cài đặt\n| a | b |\n```bash\ngft version\n```\n")
    assert compare_sections(english, vietnamese, label="## ") == [
        "## 1: block order differs (English='code→table', Vietnamese='table→code')"
    ]


def test_unnumbered_pair_reports_a_missing_section(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "limits.md").write_text("# Limits\n\n## Quotas\n\n`100 GB`.\n", encoding="utf-8")
    (docs / "limits.vi.md").write_text(
        "# Giới hạn\n\n## Hạn mức\n\n`100 GB`.\n\n## Extra\n\n`5`.\n", encoding="utf-8"
    )
    problems = check_pair(docs / "limits.md", docs / "limits.vi.md")
    assert any("section numbering differs" in problem for problem in problems)


def test_preamble_claims_stop_at_the_first_numbered_section() -> None:
    text = "Quota `100 GB`.\n\n```bash\necho 4242\n```\n\n## 1. Alpha\n`344` modules\n"
    assert read_preamble_claims(text) == {"100"}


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
    _write_pair(tmp_path, MATCHING, MATCHING_VI)
    assert check_pair(tmp_path / "README.md", tmp_path / "README.vi.md", structured=True) == []


def test_numbering_difference_is_reported(tmp_path: Path) -> None:
    _write_pair(tmp_path, MATCHING, MATCHING_VI.replace("## 2. Beta", "## 3. Beta"))
    problems = check_pair(tmp_path / "README.md", tmp_path / "README.vi.md", structured=True)
    assert any("section numbering differs" in problem for problem in problems)


def test_structure_and_claim_differences_are_reported(tmp_path: Path) -> None:
    broken = (
        MATCHING_VI.replace("```bash\necho hi\n```\n", "")
        .replace("| A | B |\n", "")
        .replace("`344`", "`343`")
    )
    _write_pair(tmp_path, MATCHING, broken)
    problems = check_pair(tmp_path / "README.md", tmp_path / "README.vi.md", structured=True)
    assert any("code-block count" in problem for problem in problems)
    assert any("table-row count" in problem for problem in problems)
    assert any("numeric claims differ" in problem for problem in problems)


def test_subsection_difference_is_reported() -> None:
    english = read_sections("## 1. Alpha\n### One\n### Two\n")
    vietnamese = read_sections("## 1. Alpha\n### Một\n")
    problems = compare_sections(english, vietnamese)
    assert problems == ["§1: ### count differs (English=2, Vietnamese=1)"]


def test_localised_grouping_is_not_a_claim_difference() -> None:
    english = read_sections("## 1. Alpha\n`3,687` tests at `2.0` MiB/s\n")
    vietnamese = read_sections("## 1. Alpha\n`3.687` bài test với `2,0` MiB/s\n")
    assert compare_sections(english, vietnamese) == []


def test_compare_claims_names_the_side_that_holds_the_figure() -> None:
    problems = compare_claims("a.md / a.vi.md", {"3687"}, {"3095"})
    assert problems == [
        "a.md / a.vi.md: numeric claims differ (only in the English file=['3687'], "
        "only in the Vietnamese file=['3095'])"
    ]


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


def test_discover_pairs_collects_the_readme_and_docs_pairs(tmp_path: Path) -> None:
    _write_pair(tmp_path, MATCHING, MATCHING_VI)
    docs = tmp_path / "docs" / "guides"
    docs.mkdir(parents=True)
    (docs / "quickstart.md").write_text(GUIDE_EN, encoding="utf-8")
    (docs / "quickstart.vi.md").write_text(GUIDE_VI, encoding="utf-8")
    (docs / "orphan.vi.md").write_text(GUIDE_VI, encoding="utf-8")
    pairs = discover_pairs(tmp_path)
    names = [
        (english.relative_to(tmp_path).as_posix(), structured) for english, _, structured in pairs
    ]
    assert names == [("README.md", True), ("docs/guides/quickstart.md", False)]


def test_docs_pair_reports_an_extra_section(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "limits.md").write_text(GUIDE_EN, encoding="utf-8")
    (docs / "limits.vi.md").write_text(GUIDE_EN + "\n## Extra\n\n### Section\n", encoding="utf-8")
    problems = check_pair(docs / "limits.md", docs / "limits.vi.md", structured=False)
    assert any("heading levels differ" in problem for problem in problems)
    assert any("list-item count" not in problem for problem in problems)


def test_docs_pair_with_matching_skeletons_passes(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    body_en = "## 1. Width\n\n- one\n- two\n\n| a | b |\n|---|---|\n| `1` | `2` |\n"
    body_vi = "## 1. Độ rộng\n\n- một\n- hai\n\n| a | b |\n|---|---|\n| `1` | `2` |\n"
    (docs / "limits.md").write_text("# Limits\n\n" + body_en, encoding="utf-8")
    (docs / "limits.vi.md").write_text("# Giới hạn\n\n" + body_vi, encoding="utf-8")
    assert check_pair(docs / "limits.md", docs / "limits.vi.md") == []


def test_docs_pair_reports_a_stale_figure(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "limits.md").write_text(GUIDE_EN, encoding="utf-8")
    (docs / "limits.vi.md").write_text(GUIDE_VI.replace("100 GB", "50 GB"), encoding="utf-8")
    problems = check_pair(docs / "limits.md", docs / "limits.vi.md")
    assert problems and "numeric claims differ" in problems[0]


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


def test_main_json_report_lists_scopes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_pair(tmp_path, MATCHING, MATCHING_VI)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "limits.md").write_text(GUIDE_EN, encoding="utf-8")
    (docs / "limits.vi.md").write_text(GUIDE_VI, encoding="utf-8")
    assert main(["--root", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["problems"] == []
    assert [entry["scope"] for entry in report["pairs"]] == [
        "structure+numbers+toc",
        "structure+numbers",
    ]


def test_gate_runs_inside_the_standard_docs_task() -> None:
    assert ("tools/quality/check_doc_parity.py",) in TASKS["docs"]


def test_repository_documentation_pairs_are_in_parity() -> None:
    assert main([]) == 0


def test_read_commands_strips_env_prefixes_indentation_and_comments() -> None:
    text = (
        "```bash\n"
        "gft upload ./a.pdf --json   # translated comment\n"
        "  GFT_KEY='k' gft encrypt ./b.sql -o ./b.enc --key-env GFT_KEY --json\n"
        "tar -czf - ./logs | gft stream-upload --name logs.tar.gz\n"
        "```\n"
    )
    assert read_commands(text) == {
        "gft upload ./a.pdf --json",
        "gft encrypt ./b.sql -o ./b.enc --key-env GFT_KEY --json",
    }


def test_compare_commands_reports_the_side_with_the_extra_example() -> None:
    english = "```bash\ngft upload ./a.pdf --json\ngft dl CODE -o ./downloads --json\n```\n"
    vietnamese = "```bash\ngft upload ./a.pdf --json\ngft download CODE --json\n```\n"
    problems = compare_commands("a.md / a.vi.md", english, vietnamese)
    assert problems == [
        "a.md / a.vi.md: example commands differ "
        "(only in the English file=['gft dl CODE -o ./downloads --json'], "
        "only in the Vietnamese file=['gft download CODE --json'])"
    ]


def test_docs_pair_reports_a_divergent_example(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "cookbook.md").write_text("```bash\ngft links CODE --json\n```\n", encoding="utf-8")
    (docs / "cookbook.vi.md").write_text("```bash\ngft links CODE\n```\n", encoding="utf-8")
    problems = check_pair(docs / "cookbook.md", docs / "cookbook.vi.md")
    assert problems and "example commands differ" in problems[0]


def test_read_identifiers_keeps_only_things_the_product_has() -> None:
    line = (
        "Pass `--chunk-size` with `GFT_KEY`, read `error.code`, see `cli-options.md`, "
        "run `gft version`, send `HEAD`; a sentence such as "
        "`gft check does not accept --lang.` is prose, not an identifier."
    )
    assert read_identifiers(line) == {
        "--chunk-size",
        "GFT_KEY",
        "error.code",
        "cli-options.md",
        "gft version",
        "HEAD",
    }


def test_read_identifiers_ignores_translated_prose_and_formulas() -> None:
    line = "Tính `kích thước / --chunk-size` rồi đối chiếu `1.000.000` trang."
    assert read_identifiers(line) == set()


def test_compare_identifiers_reports_the_side_with_the_extra_identifier() -> None:
    assert compare_identifiers("§3", {"--json", "--lang"}, {"--json"}) == [
        "§3: identifiers differ (only in the English file=['--lang'], "
        "only in the Vietnamese file=[])"
    ]
    assert compare_identifiers("§3", {"--json"}, {"--json", "NO_COLOR"}) == [
        "§3: identifiers differ (only in the English file=[], "
        "only in the Vietnamese file=['NO_COLOR'])"
    ]
    assert compare_identifiers("§3", {"--json"}, {"--json"}) == []


def test_read_order_collapses_runs_and_ignores_prose() -> None:
    text = (
        "## 1. Title\n\n"
        "- one\n- two\n\n"
        "A paragraph between the list and the block.\n\n"
        "### Detail\n\n"
        "```bash\ngft version --json\n```\n\n"
        "- three\n"
    )
    section = read_sections(text)[0]
    assert read_order(section) == "list→h3→code→list"


def test_sections_that_differ_only_in_list_vs_code_position_are_flagged() -> None:
    english = "## 1. Title\n\n- one\n\n```bash\ngft version --json\n```\n"
    vietnamese = "## 1. Title\n\n```bash\ngft version --json\n```\n\n- một\n"
    problems = compare_sections(read_sections(english), read_sections(vietnamese))
    assert any("block order differs" in problem for problem in problems), problems


def test_a_docs_pair_reports_a_divergent_identifier(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "cookbook.md").write_text("## 1. Title\n\nUse `--lang` here.\n", encoding="utf-8")
    (docs / "cookbook.vi.md").write_text("## 1. Title\n\nDùng tiếng Việt.\n", encoding="utf-8")
    problems = check_pair(docs / "cookbook.md", docs / "cookbook.vi.md")
    assert problems and "identifiers differ" in problems[0]


def test_read_identifiers_keeps_words_shouted_in_full_caps() -> None:
    line = "Send `HEAD`, then `CONNECT`; `CHANGELOG` is updated; the argument is `TARGET`."
    assert read_identifiers(line) == {"HEAD", "CONNECT", "CHANGELOG", "TARGET"}


def test_read_identifiers_ignores_lowercase_tool_names_and_translated_prose() -> None:
    assert read_identifiers("Run `ruff` and `pytest`, then open `cli-options.md`.") == {
        "cli-options.md"
    }
    assert read_identifiers("Chạy `kích thước / --chunk-size` và `1.000.000` trang.") == set()


def test_a_docs_pair_reports_a_shouted_constant_left_as_prose(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "sync.md").write_text("## 1. Pull\n\nThe argument is `TARGET`.\n", encoding="utf-8")
    (docs / "sync.vi.md").write_text("## 1. Kéo\n\nĐối số là đích từ xa.\n", encoding="utf-8")
    problems = check_pair(docs / "sync.md", docs / "sync.vi.md")
    assert problems and "identifiers differ" in problems[0]
    assert "TARGET" in problems[0]
