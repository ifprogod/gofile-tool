"""Documented fixed upload hosts plus concurrent RTT probing for `fastest` region selection."""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from types import MappingProxyType
from typing import Any, Callable

REGIONAL_UPLOAD_URLS = MappingProxyType(
    {
        "eu-par": "https://upload-eu-par.gofile.io/uploadfile",
        "na-phx": "https://upload-na-phx.gofile.io/uploadfile",
        "na-nyc": "https://upload-na-nyc.gofile.io/uploadfile",
        "ap-sgp": "https://upload-ap-sgp.gofile.io/uploadfile",
        "ap-hkg": "https://upload-ap-hkg.gofile.io/uploadfile",
        "ap-tyo": "https://upload-ap-tyo.gofile.io/uploadfile",
        "ap-syd": "https://upload-ap-syd.gofile.io/uploadfile",
        "sa-sao": "https://upload-sa-sao.gofile.io/uploadfile",
    }
)
UPLOAD_REGIONS = ("auto", "fastest", *REGIONAL_UPLOAD_URLS)


def probe_fastest_region(
    session_factory: Callable[[], Any], timeout: float = 4.0
) -> tuple[str, str]:
    """Probe documented Gofile regional upload hosts concurrently and return (region, url)."""

    def probe_one(region: str, url: str) -> tuple[float, str, str]:
        """Measure one region with an `OPTIONS` request and return its latency."""
        started = time.monotonic()
        with session_factory() as session:
            with session.options(url, timeout=min(timeout, 3.5), allow_redirects=False) as resp:
                if resp.status_code >= 500:
                    raise RuntimeError("regional endpoint unhealthy")
        return time.monotonic() - started, region, url

    best: list[tuple[float, str, str]] = []
    with ThreadPoolExecutor(max_workers=len(REGIONAL_UPLOAD_URLS)) as pool:
        futures = [
            pool.submit(probe_one, region, url) for region, url in REGIONAL_UPLOAD_URLS.items()
        ]
        for future in as_completed(futures):
            try:
                best.append(future.result())
            except Exception as exc:
                _ = exc
    if not best:
        return "auto", "https://upload.gofile.io/uploadfile"
    best.sort(key=lambda item: item[0])
    return best[0][1], best[0][2]
