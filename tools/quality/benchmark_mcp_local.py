#!/usr/bin/env python3
"""Measure a local, credential-free MCP stdio workflow on generated files.

The benchmark separates process start + protocol initialization, tools/list,
and a bounded gofile_plan_upload call. It creates a temporary synthetic tree,
passes no GoFile credentials, enables no network tools, and removes the fixture
on exit. Results are local diagnostic evidence, not a live-service claim.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

DEFAULT_FILES = 1_000
DEFAULT_FILE_BYTES = 4 * 1024
MAX_FILES = 100_000
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024


def _positive_int(value: str) -> int:
    """Parse a positive CLI integer."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _non_negative_int(value: str) -> int:
    """Parse a non-negative CLI integer."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return parsed


def _percentile(values: list[float], percentile: float) -> float:
    """Return nearest-rank percentile for a nonempty sample."""
    if not values or not 0 < percentile <= 1:
        raise ValueError("percentile requires samples and a value in (0, 1]")
    ordered = sorted(values)
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def _summary(values: list[float]) -> dict[str, float | int]:
    """Summarize millisecond samples without interpolation at small sample sizes."""
    return {
        "n": len(values),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(_percentile(values, 0.95), 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
    }


def _make_fixture(root: Path, files: int, file_bytes: int) -> int:
    """Create a deterministic nested fixture and return its total payload bytes."""
    payload = b"gft-mcp-local-fixture\n"
    block = (payload * (file_bytes // len(payload) + 1))[:file_bytes]
    directories = min(20, files)
    for directory_index in range(directories):
        folder = root / f"group-{directory_index:03d}"
        folder.mkdir()
    for file_index in range(files):
        folder = root / f"group-{file_index % directories:03d}"
        (folder / f"fixture-{file_index:06d}.bin").write_bytes(block)
    return files * file_bytes


def _child_environment() -> dict[str, str]:
    """Pass only ordinary process/runtime variables; never inherit GoFile credentials."""
    names = (
        "PATH",
        "HOME",
        "SYSTEMROOT",
        "WINDIR",
        "TMPDIR",
        "TEMP",
        "TMP",
        "LANG",
        "LC_ALL",
        "PYTHONPATH",
        "VIRTUAL_ENV",
    )
    environment = {name: os.environ[name] for name in names if name in os.environ}
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


async def _one_run(
    root: Path, expected_files: int, expected_bytes: int
) -> tuple[float, float, float, int]:
    """Start one local MCP server and time initialize/list/plan round trips."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-c",
            "from gofile_tool.integrations.mcp.launcher import main; raise SystemExit(main())",
            "--read-root",
            str(root),
            "--max-plan-files",
            str(max(DEFAULT_FILES, expected_files)),
        ],
        env=_child_environment(),
    )
    start = time.perf_counter()
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            initialized = time.perf_counter()
            tools = await session.list_tools()
            listed = time.perf_counter()
            plan = await session.call_tool(
                "gofile_plan_upload", {"source": ".", "max_files": expected_files}
            )
            planned = time.perf_counter()
            if plan.is_error or not isinstance(plan.structured_content, dict):
                detail = (
                    str(getattr(plan.content[0], "text", "non-text content"))[:500]
                    if plan.content
                    else "no content"
                )
                raise RuntimeError(
                    f"MCP plan call failed or returned no structured result: {detail}"
                )
            envelope = plan.structured_content
            data = envelope.get("data")
            if envelope.get("ok") is not True or not isinstance(data, dict):
                raise RuntimeError("MCP plan call returned a non-success envelope")
            planned_files = data.get("files")
            if (
                data.get("total") != expected_files
                or not isinstance(planned_files, list)
                or len(planned_files) != expected_files
            ):
                raise RuntimeError(
                    "MCP plan file count differs from fixture: "
                    f"reported={data.get('total')}, listed={len(planned_files) if isinstance(planned_files, list) else None}, "
                    f"expected={expected_files}"
                )
            if any(
                not isinstance(item, dict) or type(item.get("size")) is not int or item["size"] < 0
                for item in planned_files
            ):
                raise RuntimeError("MCP plan returned an invalid file record")
            observed_bytes = sum(item["size"] for item in planned_files)
            if observed_bytes != expected_bytes:
                raise RuntimeError(
                    f"MCP plan byte total differs from fixture: {observed_bytes} != {expected_bytes}"
                )
            return (
                (initialized - start) * 1000,
                (listed - initialized) * 1000,
                (planned - listed) * 1000,
                len(tools.tools),
            )


def _parser() -> argparse.ArgumentParser:
    """Build the bounded benchmark argument parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--files", type=_positive_int, default=DEFAULT_FILES)
    parser.add_argument("--file-bytes", type=_non_negative_int, default=DEFAULT_FILE_BYTES)
    parser.add_argument("--repetitions", type=_positive_int, default=7)
    parser.add_argument("--warmups", type=_non_negative_int, default=1)
    parser.add_argument(
        "--work-root", type=Path, help="existing directory for the temporary fixture"
    )
    return parser


def _validate_options(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Reject unsafe fixture sizes and invalid temporary roots before creating files."""
    if args.files > MAX_FILES:
        parser.error(f"--files must be <= {MAX_FILES}")
    if args.file_bytes > MAX_FILE_BYTES:
        parser.error(f"--file-bytes must be <= {MAX_FILE_BYTES}")
    if args.files * args.file_bytes > MAX_TOTAL_BYTES:
        parser.error(f"total generated data must be <= {MAX_TOTAL_BYTES} bytes")
    if args.work_root is not None and (not args.work_root.is_dir() or args.work_root.is_symlink()):
        parser.error("--work-root must be an existing non-symlink directory")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the generated fixture benchmark and print one machine-readable JSON result."""
    parser = _parser()
    args = parser.parse_args(argv)
    _validate_options(parser, args)
    if importlib.util.find_spec("mcp") is None:
        parser.error(
            "MCP SDK is optional; install `gofile-tool[mcp]` before running this benchmark"
        )
    parent = str(args.work_root.resolve()) if args.work_root is not None else None
    with tempfile.TemporaryDirectory(prefix="gft-mcp-benchmark-", dir=parent) as temporary:
        root = Path(temporary) / "read-root"
        root.mkdir()
        total_bytes = _make_fixture(root, args.files, args.file_bytes)
        samples: dict[str, list[float]] = {
            "start_to_initialize": [],
            "tools_list": [],
            "plan_upload": [],
        }
        tool_counts: list[int] = []
        for iteration in range(args.warmups + args.repetitions):
            result = asyncio.run(_one_run(root, args.files, total_bytes))
            if iteration >= args.warmups:
                for index, name in enumerate(samples):
                    samples[name].append(result[index])
                tool_counts.append(result[3])
        report: dict[str, Any] = {
            "scope": "local synthetic fixture; MCP stdio; no network tools or credentials",
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "workload": {
                "files": args.files,
                "bytes_per_file": args.file_bytes,
                "total_bytes": total_bytes,
                "directories": min(20, args.files),
                "warmups": args.warmups,
                "repetitions": args.repetitions,
            },
            "measurements": {name: _summary(values) for name, values in samples.items()},
            "correctness": {
                "verified_plan_files": args.files,
                "verified_plan_bytes": total_bytes,
                "mcp_tool_count": tool_counts[-1],
                "tool_count_stable": len(set(tool_counts)) == 1,
            },
        }
        if not report["correctness"]["tool_count_stable"]:
            raise RuntimeError("MCP tool count changed between repetitions")
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
