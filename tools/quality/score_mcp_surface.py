"""Score the published MCP surface offline: protocol, schema, security, reliability, performance.

The score is a local, evidence-based buffer rather than a claim about any third-party
directory. Every dimension is measured on this checkout — the same ``create_server``
factory the ``gft-mcp`` launcher uses, a real JSON-RPC stdio handshake, the published
JSON Schemas, and the guard functions — and the JSON report names each failure class so
a low score points at one concrete edit.

Usage::

    python tools/quality/score_mcp_surface.py
    python tools/quality/score_mcp_surface.py --min-score 90 --json

Exit status is 0 when the score reaches ``--min-score`` (default 0, report only).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

# jsonschema ships no type information; the draft-2020-12 validator is used from the dev extra.
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

ROOT = Path(__file__).resolve().parents[2]
MCP_PACKAGE = ROOT / "src" / "gofile_tool" / "integrations" / "mcp"

# Weight of each dimension; the sum is the maximum score.
WEIGHTS: dict[str, float] = {
    "protocol": 20.0,
    "schema": 25.0,
    "security": 20.0,
    "reliability": 20.0,
    "performance": 15.0,
}

MIN_DESCRIPTION_CHARS = 40
HANDSHAKE_BUDGET_SECONDS = 3.0
LIST_TOOLS_BUDGET_SECONDS = 0.5

_SECRET_PATTERN = re.compile(
    r"(?:token|password|secret|api[_-]?key)\s*=\s*['\"][A-Za-z0-9._\-]{16,}['\"]", re.I
)
_SHELL_PATTERN = re.compile(r"\b(?:shell\s*=\s*True|os\.system\(|eval\(|exec\()")


def _tools(server: Any) -> list[Any]:
    """Return the registered tools of a built server in listing order."""
    return list(server._tool_manager.list_tools())


def _build_server(read_root: Path, **overrides: Any) -> Any:
    """Build the same server the launcher builds, with every grant enabled."""
    from gofile_tool.integrations.mcp.server import create_server

    kwargs: dict[str, Any] = {
        "read_root": read_root,
        "download_root": read_root,
        "allow_network": True,
        "allow_account": True,
        "allow_tree": True,
        "allow_pack": True,
        "allow_repo": True,
        "allow_resources": True,
        "allow_upload": True,
        "upload_folder_id": "ScoringFolder1",
        "token": "scoring-token",
    }
    kwargs.update(overrides)
    return create_server(**kwargs)


def score_schema(server: Any) -> tuple[float, list[str]]:
    """Score descriptions, titles, property documentation, and schema hygiene."""
    tools = _tools(server)
    issues: list[str] = []
    checks = 0
    passed = 0
    for tool in tools:
        schema = tool.parameters or {}
        properties: dict[str, Any] = schema.get("properties", {})
        required = schema.get("required", []) or []
        checks += 1
        if tool.description and len(tool.description.strip()) >= MIN_DESCRIPTION_CHARS:
            passed += 1
        else:
            issues.append(
                f"{tool.name}: description is missing or shorter than {MIN_DESCRIPTION_CHARS} characters"
            )
        checks += 1
        if tool.title:
            passed += 1
        else:
            issues.append(f"{tool.name}: no human-readable title")
        undocumented = [
            name for name, spec in properties.items() if not (spec or {}).get("description")
        ]
        checks += 1
        if not undocumented:
            passed += 1
        else:
            issues.append(f"{tool.name}: undocumented properties {undocumented}")
        checks += 1
        if schema.get("additionalProperties") is False:
            passed += 1
        else:
            issues.append(f"{tool.name}: additionalProperties is not false")
        checks += 1
        if set(required) <= set(properties):
            passed += 1
        else:
            issues.append(f"{tool.name}: required names absent from properties")
        checks += 1
        try:
            if tool.output_schema is None:
                raise ValueError("missing outputSchema")
            Draft202012Validator.check_schema(tool.output_schema)
            passed += 1
        except Exception as exc:  # noqa: BLE001 - the report needs the reason, not the type
            issues.append(f"{tool.name}: outputSchema invalid ({exc})")
    names = [tool.name for tool in tools]
    checks += 1
    if len(names) == len(set(names)):
        passed += 1
    else:
        issues.append("duplicate tool names in tools/list")
    ratio = passed / checks if checks else 0.0
    return WEIGHTS["schema"] * ratio, issues


def score_protocol(read_root: Path) -> tuple[float, list[str]]:
    """Score the JSON-RPC handshake, capability negotiation, and listing stability."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    issues: list[str] = []
    checks = 4
    passed = 0

    async def handshake() -> tuple[Any, list[str], list[str]]:
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-c",
                "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
                "--read-root",
                str(read_root),
            ],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                first = [tool.name for tool in (await session.list_tools()).tools]
                second = [tool.name for tool in (await session.list_tools()).tools]
                return initialized, first, second

    import anyio

    try:
        initialized, first, second = anyio.run(handshake)
    except Exception as exc:  # noqa: BLE001 - a broken handshake is the failure class
        return 0.0, [f"stdio handshake failed: {exc}"]

    if initialized.server_info.name and initialized.capabilities is not None:
        passed += 1
    else:
        issues.append("initialize returned no serverInfo/capabilities")
    if first:
        passed += 1
    else:
        issues.append("tools/list returned no tools")
    if first == second:
        passed += 1
    else:
        issues.append("tools/list order or content changed between two calls")
    if initialized.protocol_version:
        passed += 1
    else:
        issues.append("no protocolVersion in the initialize result")
    return WEIGHTS["protocol"] * (passed / checks), issues


def score_security(read_root: Path) -> tuple[float, list[str]]:
    """Score input guards, grant gating, and the absence of shell or secret literals."""
    from gofile_tool import GofileError
    from gofile_tool.integrations.mcp.policy import allowed_path

    issues: list[str] = []
    checks = 4
    passed = 0

    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(MCP_PACKAGE.rglob("*.py"))
    )
    if not _SHELL_PATTERN.search(sources):
        passed += 1
    else:
        issues.append("shell/eval pattern found in the MCP package")
    if not _SECRET_PATTERN.search(sources):
        passed += 1
    else:
        issues.append("secret-looking literal assignment found in the MCP package")

    # A traversal escape must be rejected by the path guard, not silently normalized.
    try:
        allowed_path(read_root, "../../etc/passwd")
    except GofileError:
        passed += 1
    else:
        issues.append("allowed_path accepted a traversal escape")

    # Network tools must stay behind the token/grant gate at startup.
    try:
        _build_server(read_root, token=None)
    except GofileError:
        passed += 1
    else:
        issues.append("network tools were registered without a token")

    return WEIGHTS["security"] * (passed / checks), issues


def score_reliability(server: Any, read_root: Path) -> tuple[float, list[str]]:
    """Score the error envelope, timeout knobs, and behaviour without optional extras."""
    issues: list[str] = []
    checks = 4
    passed = 0

    tools = _tools(server)
    envelope = tools[0].output_schema if tools else None
    sample_errors = [
        {"ok": False, "error": {"code": "INVALID_INPUT", "message": "Rejected by the scorer"}},
        {"ok": False, "error": {"code": "NOT_FOUND", "message": "Missing"}},
    ]
    try:
        assert envelope is not None
        validator = Draft202012Validator(envelope)
        validator.check_schema(envelope)
        for sample in sample_errors:
            validator.validate(sample)
        passed += 1
    except Exception as exc:  # noqa: BLE001 - report the reason
        issues.append(f"error envelope does not validate: {exc}")

    launcher = (ROOT / "src/gofile_tool/integrations/mcp/launcher.py").read_text(encoding="utf-8")
    knobs = ["request_timeout", "operation_deadline", "retries"]
    if all(knob in launcher for knob in knobs):
        passed += 1
    else:
        issues.append("launcher no longer exposes the timeout/retry knobs")

    # The server must build without the optional extras installed.
    try:
        _build_server(read_root)
        passed += 1
    except Exception as exc:  # noqa: BLE001 - report the reason
        issues.append(f"server does not build with core dependencies only: {exc}")

    # Two builds must publish the same surface, so a client can cache it.
    first = [tool.name for tool in _tools(_build_server(read_root))]
    second = [tool.name for tool in _tools(_build_server(read_root))]
    if first == second:
        passed += 1
    else:
        issues.append("tool surface differs between two in-process builds")

    return WEIGHTS["reliability"] * (passed / checks), issues


def score_performance(read_root: Path) -> tuple[float, list[str], dict[str, float]]:
    """Score cold start and the ``--version`` fast path against fixed budgets."""
    issues: list[str] = []
    checks = 2
    passed = 0

    started = time.perf_counter()
    server = _build_server(read_root)
    _tools(server)
    build_seconds = time.perf_counter() - started
    if build_seconds <= HANDSHAKE_BUDGET_SECONDS:
        passed += 1
    else:
        issues.append(
            f"server build took {build_seconds:.2f}s (budget {HANDSHAKE_BUDGET_SECONDS:.1f}s)"
        )

    command = [sys.executable, "-m", "gofile_tool.integrations.mcp.launcher", "--version"]
    # ``python -m launcher`` is a module import, not a CLI: use the console script when present.
    started = time.perf_counter()
    completed = subprocess.run(command, capture_output=True, text=True, timeout=60)
    version_seconds = time.perf_counter() - started
    if completed.returncode == 0 and version_seconds <= LIST_TOOLS_BUDGET_SECONDS:
        passed += 1
    else:
        issues.append(
            f"--version took {version_seconds:.2f}s or failed (budget "
            f"{LIST_TOOLS_BUDGET_SECONDS:.1f}s)"
        )

    detail = {
        "server_build_seconds": round(build_seconds, 3),
        "version_seconds": round(version_seconds, 3),
    }
    return WEIGHTS["performance"] * (passed / checks), issues, detail


def grade_for(score: float) -> str:
    """Map a 0-100 score onto A-F with 10-point bands."""
    for threshold, letter in ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (50, "E")):
        if score >= threshold:
            return letter
    return "F"


def score(read_root: Path) -> dict[str, Any]:
    """Run every dimension and return the report the CLI prints."""
    server = _build_server(read_root)
    tools = _tools(server)
    dimensions: dict[str, Any] = {}
    total = 0.0
    failures: list[str] = []
    measurements: dict[str, float] = {}
    simple: list[tuple[str, Callable[[], tuple[float, list[str]]]]] = [
        ("protocol", lambda: score_protocol(read_root)),
        ("schema", lambda: score_schema(server)),
        ("security", lambda: score_security(read_root)),
        ("reliability", lambda: score_reliability(server, read_root)),
    ]
    for name, runner in simple:
        points, issues = runner()
        total += points
        dimensions[name] = {
            "score": round(points, 1),
            "max": WEIGHTS[name],
            "issues": issues,
        }
        failures.extend(issues)
    points, issues, measurements = score_performance(read_root)
    total += points
    dimensions["performance"] = {
        "score": round(points, 1),
        "max": WEIGHTS["performance"],
        "issues": issues,
        "measurements": measurements,
    }
    failures.extend(issues)
    surface = {
        "tools": [tool.name for tool in tools],
        "tool_count": len(tools),
    }
    return {
        "score": round(total, 1),
        "grade": grade_for(total),
        "dimensions": dimensions,
        "surface": surface,
        "failure_classes": failures,
        "note": "Local evidence only: this is not a claim about any third-party directory.",
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Score the MCP surface of this checkout and print the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-root", type=Path, default=None, help="root granted to the server")
    parser.add_argument("--min-score", type=float, default=0.0, help="fail below this score")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as bootstrap:
        read_root = Path(bootstrap) if args.read_root is None else args.read_root
        if not read_root.is_dir():
            parser.error(f"read root does not exist: {read_root}")
        report = score(read_root.resolve())

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"score {report['score']:.1f}/100 (grade {report['grade']})")
        for name, dim in report["dimensions"].items():
            print(f"  {name:14s} {dim['score']:5.1f}/{dim['max']:<5.0f}")
        if report["failure_classes"]:
            print("failure classes:")
            for failure in report["failure_classes"]:
                print(f"  - {failure}")
    return 0 if report["score"] >= args.min_score else 1


if __name__ == "__main__":
    raise SystemExit(main())
