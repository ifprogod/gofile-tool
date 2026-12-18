"""Bounded cProfile of the existing generated loopback download benchmark."""

from __future__ import annotations

import argparse
import cProfile
import json
import platform
import pstats
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from tools.quality.benchmark_local_download import run


def profile_local(multipliers: Sequence[int], repetitions: int) -> dict[str, Any]:
    if (
        not multipliers
        or not 1 <= repetitions <= 10
        or any(not 1 <= n <= 1000 for n in multipliers)
    ):
        raise ValueError(
            "profile inputs must be nonempty and bounded: multipliers 1..1000, repeats 1..10"
        )
    profiler = cProfile.Profile()
    profiler.enable()
    try:
        measurement = run(multipliers, repetitions)
    finally:
        profiler.disable()
    stats = pstats.Stats(profiler).get_stats_profile()
    entries = [
        {"function": name, **asdict(record)}
        for name, record in stats.func_profiles.items()
        if "gofile_tool" in record.file_name
    ]
    entries.sort(key=lambda entry: float(entry["cumtime"]), reverse=True)
    return {
        "network_scope": "loopback fixture only",
        "profiler_overhead_included": True,
        "thread_scope": "current client thread; fixture-server threads are not profiled",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "measurement": measurement,
        "top_runtime_functions": entries[:30],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--multipliers", nargs="+", type=int, default=[10, 100, 1000])
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = profile_local(args.multipliers, args.repetitions)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
