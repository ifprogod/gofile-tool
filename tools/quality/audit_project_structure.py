#!/usr/bin/env python3
"""Inventory first-party modules without importing or executing their contents.

The report describes structure and documentation coverage, not security or
behavioral correctness. Findings require review alongside tests and contracts.
"""

import argparse
import ast
import io
import json
import tokenize
from pathlib import Path
from typing import Optional, TypedDict

ROOT = Path(__file__).resolve().parents[2]


class Comment(TypedDict):
    line: int
    text: str


class ModuleInventory(TypedDict):
    path: str
    lines: int
    module_docstring: Optional[str]
    classes: list[str]
    functions: list[str]
    from_imports: list[str]
    imports: list[str]
    comments: list[Comment]


def inspect_module(path: Path) -> ModuleInventory:
    path = Path(path).resolve()
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    imports = sorted(
        {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    )
    comments: list[Comment] = [
        {"line": token.start[0], "text": token.string}
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT and not token.string.startswith("#!")
    ]
    return {
        "path": str(path.relative_to(ROOT)),
        "lines": len(text.splitlines()),
        "module_docstring": ast.get_docstring(tree),
        "classes": [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)],
        "functions": [
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ],
        "from_imports": imports,
        "imports": sorted(
            {
                alias.name
                for node in ast.walk(tree)
                if isinstance(node, ast.Import)
                for alias in node.names
            }
        ),
        "comments": comments,
    }


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    modules = [
        inspect_module(path)
        for folder in ("src", "tools")
        for path in sorted((ROOT / folder).rglob("*.py"))
    ]
    report = {
        "scope": "All first-party runtime and maintenance Python files; static inventory only",
        "runtime_modules": sum(row["path"].startswith("src/") for row in modules),
        "maintenance_scripts": sum(row["path"].startswith("tools/") for row in modules),
        "test_files": len(list((ROOT / "tests").rglob("test_*.py"))),
        "missing_module_docstrings": [
            row["path"] for row in modules if not row["module_docstring"]
        ],
        "modules": modules,
    }
    output = args.output
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "modules"}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
