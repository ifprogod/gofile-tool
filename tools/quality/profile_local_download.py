"""Bounded cProfile of the existing generated loopback download benchmark.

Profiling is a measurement of this machine, not a promise about throughput: the numbers include
profiler overhead, and they are collected while the client talks to a synthetic loopback fixture,
never to Gofile. The report says so in its own fields (`network_scope`,
`profiler_overhead_included`, `thread_scope`) so a copied figure cannot lose that context.

Inputs are bounded on purpose - multipliers `1..1000`, repetitions `1..10` - because an unbounded
profile run on a laptop looks like a hang.

Run it as a module, `python -m tools.quality.profile_local_download --output profile.json`; the
import path needs the repository root, so the script form is not supported.

Exit codes: `0` profile written, `1` the output path exists or the inputs are out of range.
"""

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
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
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
