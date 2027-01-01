#!/usr/bin/env python3
"""Benchmark generated streaming bytes through a loopback-only fixture process.

No external service, account or user file is used. URL-policy substitution is
restricted to a single generated loopback URL, and temporary output belongs to
this invocation. Client RSS excludes the separate fixture-server process.
"""

import argparse
import hashlib
import json
import multiprocessing
import os
import platform
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from gofile_tool import Gofile
from gofile_tool.transfers import download_worker
from tools.quality.streaming_fixture import BLOCK, fixture_server

MAX_BYTES = 4 * 1024**3


def synthetic_digests(size: int) -> tuple[str, str]:
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    full, extra = divmod(size, len(BLOCK))
    for _ in range(full):
        sha.update(BLOCK)
        md5.update(BLOCK)
    sha.update(BLOCK[:extra])
    md5.update(BLOCK[:extra])
    return sha.hexdigest(), md5.hexdigest()


def memory_kib() -> tuple[Optional[int], Optional[int]]:
    try:
        import resource
    except ImportError:
        return None, None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        peak //= 1024
    current = None
    if sys.platform.startswith("linux"):
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                current = int(line.split()[1])
                break
    return current, peak


def run(
    size: int, repetitions: int, duration: float, root: Path, segments: int = 1
) -> dict[str, object]:
    if shutil.disk_usage(root).free < size + 256 * 1024**2:
        raise RuntimeError("Insufficient free disk space for generated output plus safety margin")
    expected_sha, expected_md5 = synthetic_digests(size)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    stop = ctx.Event()
    server = ctx.Process(target=fixture_server, args=(size, child, stop))
    server.start()
    child.close()
    old_guard = download_worker.trusted_download_url
    try:
        if not parent.poll(15):
            raise RuntimeError("Loopback fixture server did not start")
        port = parent.recv()
        target_url = f"http://127.0.0.1:{port}/fixture"

        def fixture_only(url: object) -> str:
            if not isinstance(url, str) or url != target_url:
                raise ValueError("Unexpected non-fixture URL")
            return url

        download_worker.http.trusted_download_url = fixture_only
        download_worker.transfer.trusted_download_url = fixture_only
        client = Gofile(token="synthetic-fixture-token", auth_mode="api", retries=0, deadline=900)
        metadata = {
            "id": "fixture",
            "name": "fixture.bin",
            "size": size,
            "md5": expected_md5,
            "link": target_url,
        }
        durations: list[float] = []
        rss_samples: list[Optional[int]] = []
        started = time.monotonic()
        while len(durations) < repetitions or time.monotonic() - started < duration:
            with tempfile.TemporaryDirectory(prefix="gft-stream-fixture-", dir=root) as directory:
                print("Synthetic temporary fixture: " + directory, file=sys.stderr)
                t0 = time.perf_counter()
                result = client._get_one(metadata, Path(directory), segments=segments)
                elapsed = time.perf_counter() - t0
                if not result.get("ok") or result.get("md5_ok") is not True:
                    raise RuntimeError(
                        "Fixture transfer or provider MD5 verification failed: " + repr(result)
                    )
                digest = hashlib.sha256()
                with (Path(directory) / "fixture.bin").open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        digest.update(chunk)
                if digest.hexdigest() != expected_sha:
                    raise RuntimeError("Independent fixture SHA-256 mismatch")
                durations.append(elapsed)
                rss_samples.append(memory_kib()[0])
        elapsed_total = time.monotonic() - started
        _current, peak = memory_kib()
        med = statistics.median(durations)
        return {
            "scope": "loopback synthetic data; separate fixture process",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "segments": segments,
            "bytes_per_transfer": size,
            "transfers": len(durations),
            "requested_duration_seconds": duration,
            "actual_duration_seconds": elapsed_total,
            "median_transfer_seconds": med,
            "median_mib_per_second": size / (1 << 20) / med,
            "client_rss_first_kib": rss_samples[0],
            "client_rss_last_kib": rss_samples[-1],
            "client_rss_max_sample_kib": max(
                (x for x in rss_samples if x is not None), default=None
            ),
            "client_peak_rss_kib": peak,
            "sha256_verified": True,
            "provider_md5_verified": True,
        }
    finally:
        download_worker.http.trusted_download_url = old_guard
        download_worker.transfer.trusted_download_url = old_guard
        parent.close()
        stop.set()
        server.join(timeout=10)
        if server.is_alive():
            server.terminate()
            server.join(timeout=10)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--bytes", type=int, default=2 * 1024**3 + 1)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--segments", type=int, default=1, help="HTTP Range segments (1..128)")
    parser.add_argument(
        "--duration", type=float, default=0, help="minimum uninterrupted seconds, up to 300"
    )
    parser.add_argument("--work-root", default=tempfile.gettempdir())
    args = parser.parse_args()
    if (
        not 1 <= args.bytes <= MAX_BYTES
        or not 1 <= args.repetitions <= 1000
        or not 1 <= args.segments <= 128
        or not 0 <= args.duration <= 300
    ):
        parser.error(
            "bytes must be 1..4 GiB, repetitions 1..1000, segments 1..128, duration 0..300 seconds"
        )
    root = Path(args.work_root)
    if not root.is_dir():
        parser.error("work-root must be an existing directory")
    print(
        json.dumps(run(args.bytes, args.repetitions, args.duration, root, args.segments), indent=2)
    )


if __name__ == "__main__":
    main()
