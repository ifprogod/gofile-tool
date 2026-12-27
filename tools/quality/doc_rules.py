"""Markdown primitives for the offline docs gate: fences, anchors, CLI grammar.

Kept separate from ``check_docs.check`` so the file walk stays readable; the
docs guard and repo layout contracts exercise these through ``check()``.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import shlex
import subprocess

from gofile_tool.cli.parser import build_parser, help_text_for_argv
from gofile_tool.errors import GofileError

_EXCLUDED = {
    "_audit",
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
                    elif arguments and arguments[0] in ("state",):
                        from gofile_tool.cli.local_state import state_parser

                        state_parser().parse_args(arguments[1:])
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
