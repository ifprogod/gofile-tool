#!/usr/bin/env python3
"""Crawl the deployed documentation site and fail on dead pages and dead links.

`--plan` prints the sequence without touching the network, so the rehearsal is safe in any
job. The crawl itself is read-only: plain `GET` requests with a fixed User-Agent, no cookies,
no credentials, a bounded timeout, and no writes outside `--output`.

The report separates three failure kinds on purpose, because they need different reactions:

- a sitemap page that does not answer `200` is a build or deploy problem;
- an internal link that 404s is a content problem — the report names the page that links it;
- an external target that 403/429s is usually a bot block, not a missing page, so it is counted
  apart from a real `404` and never fails the run. A `404` is re-checked once with a browser
  User-Agent before it is called broken, because some hosts (`crates.io`) answer `404` to any
  robot and `200` to a browser.

A link whose death is already documented — the ecosystem snapshot keeps its rows and records
which projects disappeared — belongs in `--ignore-file` (`tools/quality/link-ignore.txt`): the
crawl still fetches it, reports it as ignored, and flags an entry that resolves again so the
list does not rot in the other direction.

`.github/workflows/check-links.yml` runs this on `workflow_dispatch` and on a weekly schedule
(Mondays 04:00 UTC) with external targets on. The schedule exists because the rot it catches
arrives from outside this repository: nothing here changes when an upstream repository is
renamed, so a crawler that only runs when someone remembers is the same as no crawler.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

DEFAULT_BASE = "https://ifprogod.github.io/gofile-tool"
SITEMAP_PATH = "/sitemap-0.xml"
USER_AGENT = "gofile-tool-link-check/1 (+https://github.com/ifprogod/gofile-tool)"
# Same checker, browser shape: only used to confirm an external 404 on robot-filtered hosts.
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0 Safari/537.36 gofile-tool-link-check/1"
)
# 401/403/405/406/429/501 mean "a robot was refused", not "the page is gone".
BLOCKED_STATUSES = frozenset({401, 403, 405, 406, 429, 501})
# Transient answers worth one more try before the run calls the target blocked.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
# Hosts that answer `404` to every automated client, including a browser User-Agent, so their
# `404` proves nothing. They are reported as unconfirmable, not broken; `--strict-404` overrides.
ROBOT_404_HOSTS = ("crates.io", "npmjs.com")
# Asset URLs are checked only with `--check-assets`: a broken image is a finding, but the
# default run should stay about pages and navigation.
ASSET_SUFFIXES = (
    ".avif",
    ".css",
    ".gif",
    ".gz",
    ".ico",
    ".jpeg",
    ".jpg",
    ".js",
    ".json",
    ".mp4",
    ".pdf",
    ".png",
    ".svg",
    ".ttf",
    ".webmanifest",
    ".webp",
    ".woff",
    ".woff2",
    ".xml",
    ".zip",
)
SKIPPED_SCHEMES = ("data:", "javascript:", "mailto:", "tel:")
MAX_SOURCES_PER_LINK = 3

Fetch = Callable[[str], tuple[int, str]]


def join_url(base: str, path: str) -> str:
    """Join a root-relative path onto `base` without doubling or dropping a slash."""
    return base.rstrip("/") + "/" + path.lstrip("/")


def under_base(url: str, base: str) -> bool:
    """Report whether `url` lives under the crawled site (same origin and base path)."""
    prefix = base.rstrip("/") + "/"
    return url == base.rstrip("/") or url.startswith(prefix)


def resolve_href(href: str, page_url: str) -> Optional[str]:
    """Resolve one `href` against its page and drop fragments, schemes, and empty targets."""
    candidate = href.strip()
    if not candidate or candidate.startswith("#") or candidate.lower().startswith(SKIPPED_SCHEMES):
        return None
    absolute = urllib.parse.urljoin(page_url, candidate)
    parts = urllib.parse.urlsplit(absolute)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    path = parts.path or "/"
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def is_asset(url: str) -> bool:
    """Report whether `url` names a static asset rather than a page."""
    return urllib.parse.urlsplit(url).path.lower().endswith(ASSET_SUFFIXES)


def _hrefs(html: str) -> Iterable[str]:
    """Yield raw `href` values from an HTML document without a parser dependency."""
    lowered = html.lower()
    cursor = 0
    while True:
        found = lowered.find("href=", cursor)
        if found < 0:
            return
        index = found + len("href=")
        quote = html[index : index + 1]
        if quote not in {'"', "'"}:
            cursor = index
            continue
        end = html.find(quote, index + 1)
        if end < 0:
            return
        yield html[index + 1 : end]
        cursor = end + 1


def links_in(
    html: str, page_url: str, base: str, *, external: bool, assets: bool = False
) -> set[str]:
    """Return the absolute targets on one page, split by site scope."""
    found: set[str] = set()
    for href in _hrefs(html):
        target = resolve_href(href, page_url)
        if target is None:
            continue
        if not assets and is_asset(target):
            continue
        if under_base(target, base) != external:
            found.add(target)
    return found


def http_fetch(url: str, *, timeout: float = 20.0, user_agent: str = USER_AGENT) -> tuple[int, str]:
    """Fetch one URL and return `(status, body)`; a transport failure returns status `0`."""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            charset = response.headers.get_content_charset() or "utf-8"
            return int(response.status), response.read().decode(charset, "replace")
    except urllib.error.HTTPError as error:
        return int(error.code), ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, ""


def _status_map(
    urls: Sequence[str],
    fetch: Fetch,
    workers: int,
    *,
    retries: int = 1,
    backoff: float = 1.0,
) -> dict[str, int]:
    """Fetch every URL through a bounded pool, retrying transient answers with backoff."""

    def one(url: str) -> int:
        status = 0
        for attempt in range(retries + 1):
            status = fetch(url)[0]
            if status not in RETRY_STATUSES or attempt == retries:
                break
            time.sleep(backoff * (2**attempt))
        return status

    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip(urls, pool.map(one, urls), strict=True))


def load_ignores(paths: Sequence[Path]) -> set[str]:
    """Read documented-dead URLs from `--ignore-file` inputs; blank lines and `#` are skipped."""
    ignores: set[str] = set()
    for path in paths:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            candidate = line.strip()
            if not candidate or candidate.startswith("#"):
                continue
            if not candidate.startswith(("http://", "https://")):
                raise ValueError(f"{path}:{number}: not an absolute URL: {candidate}")
            ignores.add(candidate)
    return ignores


def _partition_ignored(
    broken: list[dict[str, Any]], blocked: list[dict[str, Any]], ignore: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Split documented-dead targets out of the failure lists."""
    ignored: list[dict[str, Any]] = []
    kept_broken: list[dict[str, Any]] = []
    kept_blocked: list[dict[str, Any]] = []
    for entry, kept in ((entry, kept_broken) for entry in broken):
        (ignored if str(entry["url"]) in ignore else kept).append(entry)
    for entry in blocked:
        (ignored if str(entry["url"]) in ignore else kept_blocked).append(entry)
    return ignored, kept_broken, kept_blocked


def _is_robot_404(url: str) -> bool:
    """Report whether `url`'s host is known to answer `404` to automated clients."""
    host = urllib.parse.urlsplit(url).netloc.rpartition("@")[2].split(":")[0].lower()
    return any(host == known or host.endswith("." + known) for known in ROBOT_404_HOSTS)


def _record(sources: dict[str, set[str]], url: str, page: str) -> None:
    """Remember up to `MAX_SOURCES_PER_LINK` pages that link `url`."""
    bucket = sources.setdefault(url, set())
    if len(bucket) < MAX_SOURCES_PER_LINK:
        bucket.add(page)


def _failures(
    statuses: dict[str, int], sources: dict[str, set[str]], *, blocked_ok: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split statuses into `(broken, blocked)` records with their linking pages."""
    broken: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for url, status in sorted(statuses.items()):
        if status == 200:
            continue
        record = {
            "url": url,
            "status": status,
            "linked_from": sorted(sources.get(url, ())),
        }
        if blocked_ok and status in BLOCKED_STATUSES:
            blocked.append(record)
        else:
            broken.append(record)
    return broken, blocked


def crawl(
    base: str = DEFAULT_BASE,
    *,
    fetch: Fetch = http_fetch,
    workers: int = 6,
    external: bool = False,
    assets: bool = False,
    limit_external: int = 0,
    recheck: Optional[Fetch] = None,
    retries: int = 1,
    backoff: float = 1.0,
    strict_404: bool = False,
    ignore: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Crawl `base` from its sitemap and return the JSON-ready report."""
    sitemap_url = join_url(base, SITEMAP_PATH)
    sitemap_status, sitemap_body = fetch(sitemap_url)
    report: dict[str, Any] = {
        "base": base,
        "user_agent": USER_AGENT,
        "sitemap": {"url": sitemap_url, "status": sitemap_status, "pages": 0},
        "pages": {"checked": 0, "broken": []},
        "internal": {"checked": 0, "broken": []},
        "external": None,
        "ok": False,
    }
    if sitemap_status != 200:
        return report
    pages = sorted({line for line in _sitemap_locations(sitemap_body) if under_base(line, base)})
    report["sitemap"]["pages"] = len(pages)
    page_statuses: dict[str, int] = {}
    bodies: dict[str, str] = {}
    if pages:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetched = list(pool.map(lambda url: (url, fetch(url)), pages))
        for url, (status, body) in fetched:
            page_statuses[url] = status
            bodies[url] = body
    internal_sources: dict[str, set[str]] = {}
    external_sources: dict[str, set[str]] = {}
    for page, body in bodies.items():
        if page_statuses.get(page) != 200:
            continue
        for target in links_in(body, page, base, external=False, assets=assets):
            _record(internal_sources, target, page)
        if external:
            for target in links_in(body, page, base, external=True, assets=assets):
                _record(external_sources, target, page)
    # A same-site link to a sitemap page is already verified by the page pass; only the
    # remaining targets cost a request.
    internal_statuses = {
        target: page_statuses[target] for target in internal_sources if target in page_statuses
    }
    internal_statuses.update(
        _status_map(
            sorted(target for target in internal_sources if target not in page_statuses),
            fetch,
            workers,
            retries=retries,
            backoff=backoff,
        )
    )
    page_broken, _ = _failures(page_statuses, {}, blocked_ok=False)
    internal_broken, _ = _failures(internal_statuses, internal_sources, blocked_ok=False)
    # A dead page is reported once, by the page pass, not again under every link to it.
    broken_pages = {str(entry["url"]) for entry in page_broken}
    report["pages"] = {"checked": len(page_statuses), "broken": page_broken}
    report["internal"] = {
        "checked": len(internal_statuses),
        "broken": [entry for entry in internal_broken if str(entry["url"]) not in broken_pages],
    }
    if external:
        targets = sorted(external_sources)
        if limit_external:
            targets = targets[:limit_external]
        external_statuses = _status_map(targets, fetch, workers, retries=retries, backoff=backoff)
        rechecked = _recheck_robot_404s(external_statuses, recheck) if recheck else []
        external_broken, external_blocked = _failures(
            external_statuses, external_sources, blocked_ok=True
        )
        if not strict_404:
            external_broken, external_blocked = _park_robot_404s(external_broken, external_blocked)
        ignored = _documented_dead(external_statuses, external_broken, external_blocked, ignore)
        report["external"] = {
            "checked": len(external_statuses),
            "ok": sum(1 for status in external_statuses.values() if status == 200),
            "blocked": external_blocked,
            "broken": external_broken,
            "rechecked": rechecked,
            "ignored": ignored[0],
            "stale_ignores": ignored[1],
        }
    report["ok"] = (
        sitemap_status == 200
        and not report["pages"]["broken"]
        and not report["internal"]["broken"]
        and (report["external"] is None or not report["external"]["broken"])
    )
    return report


def _documented_dead(
    statuses: dict[str, int],
    broken: list[dict[str, Any]],
    blocked: list[dict[str, Any]],
    ignore: Optional[set[str]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Split documented-dead targets out of the failures and find ignores that came back."""
    if not ignore:
        return [], []
    ignored, kept_broken, kept_blocked = _partition_ignored(broken, blocked, ignore)
    broken[:] = kept_broken
    blocked[:] = kept_blocked
    stale = sorted(url for url in ignore if statuses.get(url) == 200)
    return ignored, stale


def _park_robot_404s(
    broken: list[dict[str, Any]], blocked: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Move `404`s from robot-filtered hosts into `blocked`, where they cannot fail the run."""
    parked = list(blocked)
    remaining: list[dict[str, Any]] = []
    for entry in broken:
        if entry["status"] == 404 and _is_robot_404(str(entry["url"])):
            parked.append(
                {
                    **entry,
                    "reason": "host answers 404 to automated clients; confirm it in a browser",
                }
            )
        else:
            remaining.append(entry)
    return remaining, parked


def _recheck_robot_404s(statuses: dict[str, int], recheck: Fetch) -> list[dict[str, Any]]:
    """Confirm external `404`s with a browser User-Agent and keep the ones that answer.

    A host that filters robots answers `404` to the checker and `200` to a browser; without this
    pass every such host would be reported as a dead link.
    """
    confirmed: list[dict[str, Any]] = []
    for url, status in sorted(statuses.items()):
        if status != 404:
            continue
        browser_status, _ = recheck(url)
        if browser_status == 200:
            statuses[url] = 200
            confirmed.append(
                {
                    "url": url,
                    "status": status,
                    "browser_status": browser_status,
                    "reason": "404 for the checker User-Agent, 200 for a browser User-Agent",
                }
            )
    return confirmed


def _sitemap_locations(xml: str) -> list[str]:
    """Extract `<loc>` values from a sitemap document."""
    locations: list[str] = []
    cursor = 0
    while True:
        start = xml.find("<loc>", cursor)
        if start < 0:
            return locations
        end = xml.find("</loc>", start)
        if end < 0:
            return locations
        locations.append(xml[start + len("<loc>") : end].strip())
        cursor = end + len("</loc>")


def plan(base: str, *, external: bool, assets: bool) -> dict[str, Any]:
    """Return the crawl sequence without contacting the site."""
    return {
        "base": base,
        "user_agent": USER_AGENT,
        "steps": [
            {"step": "sitemap", "request": join_url(base, SITEMAP_PATH)},
            {"step": "pages", "request": "every <loc> under the site base"},
            {
                "step": "internal-links",
                "request": "every same-site target on a fetched page"
                + (" (including assets)" if assets else ""),
            },
            {
                "step": "external-links",
                "request": "every off-site target on a fetched page"
                if external
                else "skipped; pass --external to include",
            },
            {"step": "report", "request": "stdout, plus --output FILE when set"},
        ],
    }


def _summary_lines(report: dict[str, Any]) -> list[str]:
    """Render the human summary of one report."""
    pages, internal = report["pages"], report["internal"]
    lines = [
        f"base       {report['base']}",
        f"sitemap    {report['sitemap']['status']} ({report['sitemap']['pages']} pages)",
        f"pages      {pages['checked']} checked, {len(pages['broken'])} broken",
        f"internal   {internal['checked']} checked, {len(internal['broken'])} broken",
    ]
    external = report["external"]
    if external is None:
        lines.append("external   skipped (pass --external)")
    else:
        line = (
            f"external   {external['checked']} checked, {external['ok']} ok, "
            f"{len(external['blocked'])} bot-blocked, {len(external['broken'])} broken"
        )
        if external["rechecked"]:
            line += f", {len(external['rechecked'])} confirmed by re-check"
        if external["ignored"]:
            line += f", {len(external['ignored'])} documented dead"
        lines.append(line)
    for section, label in (("pages", "page"), ("internal", "internal")):
        lines.extend(
            f"FAILED {label} {failure['status']} {failure['url']} "
            f"<- {', '.join(failure['linked_from']) or 'sitemap'}"
            for failure in report[section]["broken"]
        )
    lines.extend(
        f"FAILED external {failure['status']} {failure['url']} "
        f"<- {', '.join(failure['linked_from'])}"
        for failure in (external or {}).get("broken", [])
    )
    lines.extend(
        f"STALE ignore resolves again, drop it: {url}"
        for url in (external or {}).get("stale_ignores", [])
    )
    lines.append("ok" if report["ok"] else "broken links found")
    return lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the crawl and return `0` (clean), `1` (broken), or `6` (unreachable site)."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default=DEFAULT_BASE, help="site base URL to crawl")
    parser.add_argument("--external", action="store_true", help="also check off-site targets")
    parser.add_argument(
        "--limit-external",
        type=int,
        default=0,
        help="check at most N external targets, 0 = all",
    )
    parser.add_argument("--check-assets", action="store_true", help="check asset URLs too")
    parser.add_argument("--workers", type=int, default=6, help="parallel requests, 1..16")
    parser.add_argument("--timeout", type=float, default=20.0, help="per-request timeout")
    parser.add_argument("--retries", type=int, default=1, help="retries for 429/5xx, 0..3")
    parser.add_argument(
        "--strict-404",
        action="store_true",
        help="report robot-filtered-host 404s as broken instead of unconfirmable",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--output", help="also write the JSON report to this file")
    parser.add_argument(
        "--ignore-file",
        action="append",
        default=[],
        type=Path,
        help="file of documented-dead URLs, one per line, reported but never fatal",
    )
    parser.add_argument("--plan", action="store_true", help="print the crawl plan only")
    args = parser.parse_args(argv)
    if args.plan:
        print(json.dumps(plan(args.base, external=args.external, assets=args.check_assets)))
        return 0
    if not 1 <= args.workers <= 16:
        parser.error("--workers must be 1..16")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.limit_external < 0:
        parser.error("--limit-external must be nonnegative")
    if not 0 <= args.retries <= 3:
        parser.error("--retries must be 0..3")
    try:
        ignore = load_ignores(args.ignore_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    report = crawl(
        args.base,
        fetch=lambda url: http_fetch(url, timeout=args.timeout),
        workers=args.workers,
        external=args.external,
        assets=args.check_assets,
        limit_external=args.limit_external,
        recheck=(
            (lambda url: http_fetch(url, timeout=args.timeout, user_agent=BROWSER_USER_AGENT))
            if args.external
            else None
        ),
        retries=args.retries,
        strict_404=args.strict_404,
        ignore=ignore,
    )
    if args.output:
        with open(args.output, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for line in _summary_lines(report):
            print(line)
    if report["sitemap"]["status"] != 200:
        print(
            f"sitemap unreachable ({report['sitemap']['status']}); "
            "check the base URL and the deploy",
            file=sys.stderr,
        )
        return 6
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
