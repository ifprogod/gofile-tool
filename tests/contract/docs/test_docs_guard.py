"""Documentation checks do not execute shell snippets or contact providers."""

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
    for name in ("README.md", "README.en.md"):
        text = (root / name).read_text(encoding="utf-8")
        headings = re.findall(r"^## (\d+)\. ", text, re.MULTILINE)
        entries = re.findall(r"^(\d+)\. \[.*\]\(#", text.split("## 1.", 1)[0], re.MULTILINE)
        assert headings == entries, name
