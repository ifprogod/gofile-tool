#!/usr/bin/env python3
"""Measure synthetic local download sizes; not a Gofile or production benchmark.

This developer-only harness uses the bundled loopback simulator and generated
bytes. It deliberately substitutes the production URL policy only for that
local fixture; no account credentials or remote Gofile requests are used.
"""

import argparse
import hashlib
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional, Sequence

from gofile_tool import Gofile
from gofile_tool.api import transport
from gofile_tool.transfers import download_worker
from tests.fixtures.service import BODY, service


def peak_rss_kib() -> Optional[int]:
    try:
        import resource
    except ImportError:
        return None
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value // 1024 if sys.platform == "darwin" else value


def run(multipliers: Sequence[int], repetitions: int) -> dict[str, object]:
    results: list[dict[str, object]] = []
    original_api, original_guard = transport.client.API, download_worker.trusted_download_url
    try:
        with tempfile.TemporaryDirectory(prefix="gft-benchmark-fixture-") as temporary:
            print("Synthetic benchmark directory: " + temporary, file=sys.stderr)
            with service() as (base, state):
                transport.client.API = base

                def fixture_only(url: object) -> str:
                    if not isinstance(url, str) or not url.startswith(base + "/store/"):
                        raise ValueError("Unexpected non-fixture URL")
                    return url

                download_worker.http.trusted_download_url = fixture_only
                download_worker.transfer.trusted_download_url = fixture_only
                client = Gofile(token="local-benchmark-fixture-token", auth_mode="api", retries=0)
                for multiplier in multipliers:
                    content = BODY * multiplier
                    identifier = "bench" + str(multiplier)
                    state["files"][identifier] = content
                    expected = hashlib.sha256(content).hexdigest()
                    measurements = []
                    for i in range(repetitions):
                        output = Path(temporary) / f"case-{multiplier}-{i}"
                        started = time.perf_counter()
                        files = client.download(identifier, output, workers=1)
                        elapsed = time.perf_counter() - started
                        if len(files) != 1 or not files[0].get("ok"):
                            raise RuntimeError("Local fixture download failed")
                        digest = hashlib.sha256()
                        with (output / (identifier + ".bin")).open("rb") as stream:
                            for chunk in iter(lambda: stream.read(1 << 20), b""):
                                digest.update(chunk)
                        if digest.hexdigest() != expected:
                            raise RuntimeError("Synthetic fixture checksum mismatch")
                        measurements.append(elapsed)
                    median = statistics.median(measurements)
                    results.append(
                        {
                            "multiplier": multiplier,
                            "bytes": len(content),
                            "repetitions": repetitions,
                            "seconds": measurements,
                            "median_seconds": median,
                            "median_mib_per_second": len(content) / (1 << 20) / median,
                            "peak_rss_kib_cumulative": peak_rss_kib(),
                            "sha256_verified": True,
                        }
                    )
    finally:
        transport.client.API = original_api
        download_worker.http.trusted_download_url = original_guard
        download_worker.transfer.trusted_download_url = original_guard
    return {"scope": "loopback simulator; includes fixture server in process", "results": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--multipliers", nargs="+", type=int, default=[10, 100, 1000])
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 10 or any(not 1 <= value <= 1000 for value in args.multipliers):
        parser.error("multipliers must be 1..1000 and repetitions must be 1..10")
    print(json.dumps(run(args.multipliers, args.repetitions), indent=2))


if __name__ == "__main__":
    main()
