"""Documentation checks do not execute shell snippets or contact providers."""

import subprocess

from tools.quality.check_docs import check


def test_docs_guard_rejects_broken_anchor_in_nested_badge(tmp_path):
    (tmp_path / "README.md").write_text(
        "[![badge](https://example.invalid/a.svg)](guide.md#absent)\n"
    )
    (tmp_path / "guide.md").write_text("# Present\n")
    result = check(tmp_path)
    assert any("anchor" in issue for issue in result["issues"])


def test_docs_guard_rejects_invalid_python_and_json(tmp_path):
    (tmp_path / "README.md").write_text("```python\ndef broken(\n```\n```json\n{not json}\n```\n")
    result = check(tmp_path)
    assert len(result["issues"]) == 2


def test_docs_guard_ignores_quarantined_audit_corpus(tmp_path):
    source_docs = tmp_path / "docs"
    source_docs.mkdir()
    (source_docs / "README.md").write_text("# Project docs\n")
    audit_docs = tmp_path / "_audit" / "vendor" / "README.md"
    audit_docs.parent.mkdir(parents=True)
    audit_docs.write_text("```python\nnot valid python(\n```\n")
    result = check(tmp_path)
    assert result["issues"] == []
    assert result["files"] == 1


def test_docs_guard_accepts_local_anchor_and_safe_syntax(tmp_path):
    (tmp_path / "README.md").write_text("# Title\n[local](#title)\n```python\nx = 1\n```\n")
    result = check(tmp_path)
    assert result["issues"] == []
    assert result["blocks"] == 1


def test_docs_guard_parses_shell_without_execution(tmp_path):
    marker = tmp_path / "must-not-exist"
    (tmp_path / "README.md").write_text(f'```bash\ntouch "{marker}"\ngft schema --json\n```\n')
    result = check(tmp_path)
    assert result["issues"] == []
    assert not marker.exists()


def test_docs_guard_rejects_unknown_cli_option(tmp_path):
    (tmp_path / "README.md").write_text("```bash\ngft --not-a-real-option\n```\n")
    result = check(tmp_path)
    assert any("CLI grammar" in issue for issue in result["issues"])


def test_pure_docs_check_does_not_require_host_bash(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    (tmp_path / "README.md").write_text("```bash\ngft schema --json\n```\n")
    assert check(tmp_path)["issues"] == []


def test_docs_guard_uses_supervisor_help_grammar(tmp_path):
    (tmp_path / "README.md").write_text("```bash\ngft help download\ngft download --help\n```\n")
    assert check(tmp_path)["issues"] == []
    (tmp_path / "README.md").write_text("```bash\ngft help not-a-command\n```\n")
    assert any("CLI grammar" in issue for issue in check(tmp_path)["issues"])


def test_docs_guard_new_frontend_grammar_is_offline(tmp_path):
    (tmp_path / "README.md").write_text(
        "```bash\ngft ck -p weekly -x --budget 10GiB\ngft profile init --config absent.json\ngft help ck\n```\n"
    )
    assert check(tmp_path)["issues"] == []
    assert not (tmp_path / "absent.json").exists()


def test_readme_contents_include_all_numbered_sections():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    for name in ("README.md", "README.vi.md"):
        text = (root / name).read_text(encoding="utf-8")
        headings = re.findall(r"^## (\d+)\. ", text, re.MULTILINE)
        entries = re.findall(r"^(\d+)\. \[.*\]\(#", text.split("## 1.", 1)[0], re.MULTILINE)
        assert headings == entries, name


def test_prose_claims_flag_a_stale_quoted_count(tmp_path, monkeypatch):
    from tools.quality import check_site_stats as stats

    monkeypatch.setattr(stats, "ROOT", tmp_path)
    page = tmp_path / "guides.md"
    page.write_text("`gft commands --json` lists the `65` catalogued commands.\n", encoding="utf-8")
    issues = stats.check_prose(page, {"commands": (75,)})
    assert issues == ["guides.md:1: catalogued commands quotes 65, measured 75"]


def test_prose_claims_skip_dated_and_baseline_lines(tmp_path, monkeypatch):
    from tools.quality import check_site_stats as stats

    monkeypatch.setattr(stats, "ROOT", tmp_path)
    page = tmp_path / "testing.md"
    page.write_text(
        "The `0.2.4` baseline run collected `3,095` tests in `318` test modules.\n"
        "`src/gofile_tool/`, `279` runtime modules in `45` packages.\n",
        encoding="utf-8",
    )
    assert stats.check_prose(page, {"runtime": (279,)}) == []


def test_prose_claims_check_both_sides_of_a_coverage_ratio(tmp_path, monkeypatch):
    from tools.quality import check_site_stats as stats

    monkeypatch.setattr(stats, "ROOT", tmp_path)
    page = tmp_path / "verification.md"
    page.write_text("`601/602` static and `272/272` templated messages.\n", encoding="utf-8")
    issues = stats.check_prose(page, {"static": (602, 602), "templated": (272, 272)})
    assert issues == ["verification.md:1: static messages quotes 601/602, measured 602/602"]


def test_prose_claim_scope_skips_history_pages():
    from tools.quality import check_site_stats as stats

    pages = stats.prose_files()
    assert "CHANGELOG.md" not in pages
    assert "docs/development/layout-map.md" not in pages
    assert "docs/development/testing.md" in pages
    assert "README.vi.md" in pages


def test_repository_quotes_only_measured_numbers(capsys):
    from tools.quality import check_site_stats as stats

    assert stats.main() == 0
    assert "issues=[]" in capsys.readouterr().out


def test_vi_cli_reference_flags_placeholder_option_help(tmp_path):
    from tools.quality import scan_vi_cli_reference as scan

    page = tmp_path / "cli-options.vi.md"
    page.write_text("#### `--json`\n\nTham số vị trí.\n", encoding="utf-8")
    assert [flag for _, flag, _ in scan.scan_placeholders(False, page)] == ["--json"]


def test_vi_cli_reference_allows_positional_placeholder_help(tmp_path):
    from tools.quality import scan_vi_cli_reference as scan

    page = tmp_path / "cli-options.vi.md"
    page.write_text("#### `target`\n\nTham số vị trí.\n", encoding="utf-8")
    assert scan.scan_placeholders(False, page) == []


def test_vi_cli_reference_scan_reports_placeholder_rows(tmp_path, monkeypatch, capsys):
    from tools.quality import scan_vi_cli_reference as scan

    page = tmp_path / "cli-options.vi.md"
    page.write_text("#### `-r / --retries`\n\nTham số vị trí.\n", encoding="utf-8")
    monkeypatch.setattr(scan, "REFERENCE", page)
    assert scan.main([]) == 1
    printed = capsys.readouterr().out
    assert "placeholder option help" in printed
    assert "-r / --retries" in printed


def test_vi_help_translation_must_keep_flags_and_numbers(tmp_path):
    from tools.quality import scan_vi_cli_reference as scan

    catalogue = tmp_path / "cli_help_vi.json"
    catalogue.write_text(
        '{"help": {"allow --export-token (0600 kept)": "cho phép ghi đè"}}', encoding="utf-8"
    )
    (problem,) = scan.scan_catalogue(catalogue)
    assert "flags lost=['--export-token'] added=[]" in problem
    assert "numbers lost=['0600'] added=[]" in problem


def test_vi_help_translation_may_not_add_a_flag_or_a_number(tmp_path):
    from tools.quality import scan_vi_cli_reference as scan

    catalogue = tmp_path / "cli_help_vi.json"
    catalogue.write_text(
        '{"help": {"local scan takes no target": "quét cục bộ có --offline sau 30 giây"}}',
        encoding="utf-8",
    )
    (problem,) = scan.scan_catalogue(catalogue)
    assert "flags lost=[] added=['--offline']" in problem
    assert "numbers lost=[] added=['30']" in problem


def test_vi_help_translation_accepts_locale_grouping(tmp_path):
    from tools.quality import scan_vi_cli_reference as scan

    catalogue = tmp_path / "cli_help_vi.json"
    catalogue.write_text(
        '{"help": {"scan 10,000 files at 2.0 MiB/s": "quét 10.000 tệp với 2,0 MiB/s"}}',
        encoding="utf-8",
    )
    assert scan.scan_catalogue(catalogue) == []


def test_repository_help_translations_keep_every_flag_and_number():
    from tools.quality import scan_vi_cli_reference as scan

    assert scan.scan_catalogue() == []


def test_the_markdown_file_count_is_derived_not_hardcoded():
    from tools.quality import check_site_stats as gate

    counted = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=gate.ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    assert gate.markdown_files() == len(counted)
    assert gate.expected_claims()["markdown"] == (len(counted),)


def test_a_prose_sentence_that_quotes_the_wrong_markdown_count_is_reported(tmp_path, monkeypatch):
    from tools.quality import check_site_stats as gate

    measured = gate.markdown_files()
    page = tmp_path / "verification.md"
    page.write_text("`999` Markdown files are scanned.\n", encoding="utf-8")
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    issues = gate.check_prose(page, {"markdown": (measured,)})
    assert issues and "quotes 999" in issues[0]
    assert f"measured {measured}" in issues[0]
