"""Offline Markdown targets, anchors and Python/JSON syntax; not live validation."""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any, Optional, Sequence
from urllib.parse import unquote, urlsplit

from gofile_tool.cli.parser import build_parser, help_text_for_argv
from gofile_tool.errors import GofileError

_EXCLUDED = {
    ".git",
    ".venv",
    ".cache",
    "build",
    "dist",
    "reports",
    "artifacts",
    "node_modules",
    "content",
}
_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})([^\s]*)\s*$")


def _slug(heading: str) -> str:
    heading = re.sub(r"<[^>]+>", "", heading).strip().lower()
    return re.sub(r"[^\w -]", "", heading).replace(" ", "-")


def _anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        if fenced:
            continue
        heading = re.match(r"^#{1,6}\s+(.+?)(?:\s+#+)?$", line)
        if heading:
            slug = _slug(heading[1])
            n = counts.get(slug, 0)
            anchors.add(slug + ("-" + str(n) if n else ""))
            counts[slug] = n + 1
    return anchors


def _shell(snippet: str, bash_syntax: bool) -> list[str]:
    issues: list[str] = []
    if bash_syntax:
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-n"],
            input=snippet,
            text=True,
            capture_output=True,
            check=False,
            env={"PATH": os.environ.get("PATH", ""), "LC_ALL": "C"},
        )
        issues = ["shell syntax: " + result.stderr.strip()] if result.returncode else []
    parser = build_parser()
    for line in snippet.replace("\\\n", "").splitlines():
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue  # Bash above handles multiline literals and heredocs.
        while tokens and re.fullmatch(r"[A-Za-z_]\w*=.*", tokens[0]):
            tokens.pop(0)
        if not tokens or tokens[0] != "gft":
            continue
        for separator in ("|", ">", ">>", "2>", "&&", ";"):
            if separator in tokens:
                tokens = tokens[: tokens.index(separator)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                if help_text_for_argv(tokens[1:]) is None:
                    arguments = tokens[1:]
                    bootstrap = argparse.ArgumentParser(add_help=False)
                    bootstrap.add_argument("-p", "--profile")
                    bootstrap.add_argument("--config")
                    _, arguments = bootstrap.parse_known_args(arguments)
                    if arguments and arguments[0] in ("check", "ck"):
                        from gofile_tool.jobs.temp_downloads import _parser

                        check_parser = _parser()
                        # Profiles may supply the target. Validate grammar, not local config files.
                        check_parser._positionals._group_actions[0].nargs = "?"
                        check_parser.parse_args(arguments[1:])
                    elif arguments and arguments[0] in ("profile", "profiles", "config", "pf"):
                        from gofile_tool.cli.profiles import profile_parser

                        profile_parser().parse_args(arguments[1:])
                    elif arguments and arguments[0] in ("queue", "q"):
                        from gofile_tool.jobs.download_queue import queue_parser

                        queue_parser().parse_args(arguments[1:])
                    elif arguments and arguments[0] in ("skill", "sk"):
                        from gofile_tool.cli.skill_cli import skill_parser

                        skill_parser().parse_args(arguments[1:])
                    elif arguments and arguments[0] in ("commands", "examples"):
                        from gofile_tool.cli.catalog import catalog_parser

                        catalog_parser(arguments[0]).parse_args(arguments[1:])
                    else:
                        parser.parse_args(arguments)
            except GofileError:
                issues.append("CLI grammar: " + line)
            except SystemExit as exc:
                if exc.code:
                    issues.append("CLI grammar: " + line)
    return issues


def check(root: Path, *, bash_syntax: bool = False) -> dict[str, Any]:
    root = root.resolve()
    issues: list[str] = []
    files = sorted(
        p for p in root.rglob("*.md") if not (_EXCLUDED & set(p.relative_to(root).parts))
    )
    links = blocks = parsed = external = shell_blocks = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        label = str(path.relative_to(root))
        active: Optional[tuple[str, str, int]] = None
        body: list[str] = []
        prose: list[str] = []
        for number, line in enumerate(text.splitlines(), 1):
            fence = _FENCE.match(line)
            if active:
                if (
                    fence
                    and not fence[2]
                    and fence[1][0] == active[0][0]
                    and len(fence[1]) >= len(active[0])
                ):
                    blocks += 1
                    language = active[1].lower()
                    snippet = "\n".join(body)
                    try:
                        if language in {"python", "py"}:
                            ast.parse(snippet)
                            parsed += 1
                        elif language in {"bash", "sh", "shell"}:
                            shell_blocks += 1
                            issues.extend(
                                f"{label}:{active[2]}: {issue}"
                                for issue in _shell(snippet, bash_syntax)
                            )
                        elif language == "json":
                            json.loads(snippet)
                            parsed += 1
                    except (SyntaxError, ValueError) as exc:
                        issues.append(f"{label}:{active[2]}: {language} syntax: {exc}")
                    active = None
                else:
                    body.append(line)
            elif fence:
                active = (fence[1], fence[2], number)
                body = []
            else:
                prose.append(line)
        if active:
            issues.append(f"{label}:{active[2]}: unclosed code fence")
        text_links = "\n".join(prose)
        targets = _IMAGE.findall(text_links) + _LINK.findall(_IMAGE.sub("image", text_links))
        for target in targets:
            if not target.strip():
                issues.append(f"{label}: empty link target")
                continue
            target = target.split()[0].strip("<>")
            url = urlsplit(target)
            if url.scheme or url.netloc:
                external += 1
                continue
            links += 1
            destination = (path.parent / unquote(url.path)).resolve() if url.path else path
            if root != destination and root not in destination.parents:
                issues.append(f"{label}: local path escapes documentation root: {target}")
            elif not destination.exists() and destination.suffix.lower() == ".md":
                # i18n suffix structure: a neutral link
                # like `faq.md` resolves to `faq.en.md` / `faq.vi.md` on the
                # site — accept the language variant the same way.
                variant = next(
                    (
                        candidate
                        for candidate in (
                            destination.with_name(destination.stem + ".en.md"),
                            destination.with_name(destination.stem + ".vi.md"),
                        )
                        if candidate.is_file()
                    ),
                    None,
                )
                if variant is None:
                    issues.append(f"{label}: missing local target: {target}")
                else:
                    destination = variant
                    if url.fragment and unquote(url.fragment) not in _anchors(
                        destination.read_text(encoding="utf-8")
                    ):
                        issues.append(f"{label}: missing local anchor: {target}")
            elif not destination.exists():
                issues.append(f"{label}: missing local target: {target}")
            elif url.fragment and destination.suffix.lower() == ".md":
                if unquote(url.fragment) not in _anchors(destination.read_text(encoding="utf-8")):
                    issues.append(f"{label}: missing local anchor: {target}")
    return {
        "files": len(files),
        "blocks": blocks,
        "shell_blocks_cli_grammar": shell_blocks,
        "bash_syntax_checked": bash_syntax,
        "parsed_python_json_blocks": parsed,
        "local_links": links,
        "external_links_not_requested": external,
        "issues": issues,
        "scope": "offline Python/JSON/bash syntax, CLI grammar, targets and Markdown ATX anchors; no runtime/live claims",
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    result = check(args.root, bash_syntax=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
