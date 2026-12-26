"""Offline tests for the deployed-site link checker; never contacts the network."""

import json
from pathlib import Path
from typing import Any

import pytest

from tools.quality import check_links as cl

BASE = "https://docs.example.test/site"


def page(*hrefs: str) -> str:
    """Return a tiny HTML document that links `hrefs`."""
    return "<html><body>" + "".join(f'<a href="{href}">x</a>' for href in hrefs) + "</body></html>"


def sitemap(*urls: str) -> str:
    """Return a tiny sitemap listing `urls`."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?><urlset>'
        + "".join(f"<url><loc>{url}</loc></url>" for url in urls)
        + "</urlset>"
    )


def site(pages: dict[str, Any], *, sitemap_status: int = 200) -> cl.Fetch:
    """Build a fake fetcher for one site; values are status codes or `(status, body)` pairs."""

    def fetch(url: str) -> tuple[int, str]:
        if url.endswith(cl.SITEMAP_PATH):
            if sitemap_status != 200:
                return sitemap_status, ""
            listed = [key for key in pages if key.startswith(BASE)]
            return 200, sitemap(*listed)
        value = pages.get(url, 404)
        if isinstance(value, tuple):
            return value
        return value, page() if value == 200 else ""

    return fetch


def _kwargs_tolerant(fetch: cl.Fetch) -> Any:
    """Adapt a fake fetcher to `main`, which passes `timeout=` to the real one."""

    def wrapper(url: str, **_kwargs: Any) -> tuple[int, str]:
        return fetch(url)

    return wrapper


def test_join_url_keeps_one_slash():
    assert cl.join_url(BASE, "/sitemap-0.xml") == BASE + "/sitemap-0.xml"
    assert cl.join_url(BASE + "/", "sitemap-0.xml") == BASE + "/sitemap-0.xml"


@pytest.mark.parametrize(
    "href,expected",
    [
        ("#install", None),
        ("", None),
        ("mailto:someone@example.test", None),
        ("javascript:void(0)", None),
        ("/site/guides/", "https://docs.example.test/site/guides/"),
        ("../../reference/cli/", "https://docs.example.test/site/reference/cli/"),
        ("https://pypi.org/project/x/#history", "https://pypi.org/project/x/"),
    ],
)
def test_resolve_href(href, expected):
    assert cl.resolve_href(href, BASE + "/guides/quickstart/") == expected


def test_links_in_splits_site_scope_and_skips_assets():
    html = page(
        "/site/guides/",
        "/site/assets/logo.svg",
        "https://pypi.org/project/x/",
        "mailto:team@example.test",
    )
    internal = cl.links_in(html, BASE + "/", BASE, external=False)
    external = cl.links_in(html, BASE + "/", BASE, external=True)
    assert internal == {"https://docs.example.test/site/guides/"}
    assert external == {"https://pypi.org/project/x/"}
    assert cl.links_in(html, BASE + "/", BASE, external=False, assets=True) == {
        "https://docs.example.test/site/guides/",
        "https://docs.example.test/site/assets/logo.svg",
    }


def test_is_asset():
    assert cl.is_asset("https://docs.example.test/site/assets/logo.svg")
    assert not cl.is_asset("https://docs.example.test/site/guides/")


def test_clean_site_is_ok():
    fetch = site({BASE + "/": 200})
    report = cl.crawl(BASE, fetch=fetch, retries=0)
    assert report["ok"] is True
    assert report["sitemap"] == {"url": BASE + cl.SITEMAP_PATH, "status": 200, "pages": 1}
    assert report["pages"] == {"checked": 1, "broken": []}
    assert report["external"] is None


def test_broken_internal_link_names_the_linking_page():
    fetch = site({BASE + "/": (200, page("/site/missing/"))})
    report = cl.crawl(BASE, fetch=fetch, retries=0)
    assert report["ok"] is False
    assert report["internal"]["checked"] == 1
    assert report["internal"]["broken"] == [
        {
            "url": "https://docs.example.test/site/missing/",
            "status": 404,
            "linked_from": [BASE + "/"],
        }
    ]
    assert any("FAILED internal 404" in line for line in cl._summary_lines(report))


def test_broken_page_is_reported_once():
    fetch = site({BASE + "/": (200, page("/site/gone/")), BASE + "/gone/": 500})
    report = cl.crawl(BASE, fetch=fetch, retries=0)
    assert [entry["url"] for entry in report["pages"]["broken"]] == [BASE + "/gone/"]
    # The same dead page is not repeated as an internal-link failure.
    assert report["internal"]["broken"] == []


def test_link_to_a_live_page_costs_no_extra_request():
    calls: list[str] = []
    fetch = site({BASE + "/": (200, page("/site/guides/")), BASE + "/guides/": 200})

    def counting(url: str) -> tuple[int, str]:
        calls.append(url)
        return fetch(url)

    report = cl.crawl(BASE, fetch=counting, retries=0)
    assert report["ok"] is True
    assert calls.count(BASE + "/guides/") == 1


def test_unreachable_sitemap_reports_status_without_pages():
    report = cl.crawl(BASE, fetch=site({BASE + "/": 200}, sitemap_status=503), retries=0)
    assert report["ok"] is False
    assert report["sitemap"]["status"] == 503
    assert report["sitemap"]["pages"] == 0
    assert report["pages"] == {"checked": 0, "broken": []}


def test_external_broken_and_blocked_are_separated():
    html = page("https://pypi.org/project/x/", "https://npm.test/pkg", "https://dead.test/x")
    fetch = site(
        {
            BASE + "/": (200, html),
            "https://pypi.org/project/x/": 200,
            "https://npm.test/pkg": 403,
            "https://dead.test/x": 404,
        }
    )
    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0)
    assert report["ok"] is False
    assert report["external"]["checked"] == 3
    assert report["external"]["ok"] == 1
    assert [entry["url"] for entry in report["external"]["blocked"]] == ["https://npm.test/pkg"]
    assert [entry["url"] for entry in report["external"]["broken"]] == ["https://dead.test/x"]
    assert report["external"]["rechecked"] == []


def test_blocked_only_external_is_still_ok():
    fetch = site({BASE + "/": (200, page("https://npm.test/pkg")), "https://npm.test/pkg": 429})
    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0)
    assert report["ok"] is True
    assert len(report["external"]["blocked"]) == 1


def test_robot_host_404_is_unconfirmable_unless_strict():
    html = page("https://crates.io/crates/x")
    fetch = site({BASE + "/": (200, html), "https://crates.io/crates/x": 404})
    relaxed = cl.crawl(BASE, fetch=fetch, external=True, retries=0)
    assert relaxed["ok"] is True
    assert "confirm it in a browser" in relaxed["external"]["blocked"][0]["reason"]
    strict = cl.crawl(BASE, fetch=fetch, external=True, retries=0, strict_404=True)
    assert strict["ok"] is False
    assert [entry["url"] for entry in strict["external"]["broken"]] == [
        "https://crates.io/crates/x"
    ]


def test_404_is_rechecked_with_a_browser_user_agent():
    html = page("https://filtered.test/x")
    fetch = site({BASE + "/": (200, html), "https://filtered.test/x": 404})
    seen: list[str] = []

    def recheck(url: str) -> tuple[int, str]:
        seen.append(url)
        return 200, "<html></html>"

    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0, recheck=recheck)
    assert seen == ["https://filtered.test/x"]
    assert report["ok"] is True
    assert report["external"]["ok"] == 1
    assert report["external"]["rechecked"][0]["browser_status"] == 200


def test_rate_limited_target_is_retried_before_it_is_called_blocked():
    attempts: list[str] = []
    answers = {"https://slow.test/x": [429, 429, 200]}

    def fetch(url: str) -> tuple[int, str]:
        if url.endswith(cl.SITEMAP_PATH):
            return 200, sitemap(BASE + "/")
        if url == BASE + "/":
            return 200, page("https://slow.test/x")
        attempts.append(url)
        return answers[url].pop(0), ""

    report = cl.crawl(BASE, fetch=fetch, external=True, retries=2, backoff=0.0)
    assert len(attempts) == 3
    assert report["external"]["ok"] == 1


def test_limit_external_bounds_the_offsite_pass():
    html = page("https://a.test/1", "https://b.test/2", "https://c.test/3")
    fetch = site({BASE + "/": (200, html), "https://a.test/1": 200, "https://b.test/2": 200})
    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0, limit_external=1)
    assert report["external"]["checked"] == 1


def test_plan_lists_the_sequence_without_network():
    plan = cl.plan(BASE, external=False, assets=False)
    steps = [step["step"] for step in plan["steps"]]
    assert steps == ["sitemap", "pages", "internal-links", "external-links", "report"]
    assert plan["steps"][0]["request"] == BASE + cl.SITEMAP_PATH
    assert "skipped" in plan["steps"][-2]["request"]


def test_main_prints_the_plan_and_writes_the_report(tmp_path, monkeypatch, capsys):
    assert cl.main(["--plan", "--external"]) == 0
    assert json.loads(capsys.readouterr().out)["steps"][-2]["request"].startswith("every")

    monkeypatch.setattr(cl, "http_fetch", _kwargs_tolerant(site({BASE + "/": 200})))
    output = tmp_path / "links.json"
    assert cl.main(["--base", BASE, "--json", "--output", str(output), "--retries", "0"]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert json.loads(capsys.readouterr().out)["pages"]["checked"] == 1


def test_main_summary_and_failure_exit_codes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        cl, "http_fetch", _kwargs_tolerant(site({BASE + "/": (200, page("/site/missing/"))}))
    )
    assert cl.main(["--base", BASE, "--retries", "0"]) == 1
    text = capsys.readouterr().out
    assert "pages      1 checked, 0 broken" in text
    assert "broken links found" in text

    monkeypatch.setattr(
        cl, "http_fetch", _kwargs_tolerant(site({BASE + "/": 200}, sitemap_status=404))
    )
    assert cl.main(["--base", BASE, "--retries", "0"]) == 6
    assert "sitemap unreachable (404)" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["--workers", "0"],
        ["--workers", "17"],
        ["--timeout", "0"],
        ["--limit-external", "-1"],
        ["--retries", "4"],
    ],
)
def test_main_rejects_out_of_range_bounds(argv):
    with pytest.raises(SystemExit) as exit_info:
        cl.main(argv)
    assert exit_info.value.code == 2


def test_http_fetch_returns_zero_on_transport_failure(monkeypatch):
    def boom(*args: object, **kwargs: object) -> object:
        raise cl.urllib.error.URLError("offline")

    monkeypatch.setattr(cl.urllib.request, "urlopen", boom)
    assert cl.http_fetch("https://docs.example.test/site/") == (0, "")


def test_http_fetch_reports_http_errors_as_status(monkeypatch):
    def missing(*args: object, **kwargs: object) -> object:
        raise cl.urllib.error.HTTPError("https://x.test/", 404, "missing", {}, None)

    monkeypatch.setattr(cl.urllib.request, "urlopen", missing)
    assert cl.http_fetch("https://x.test/") == (404, "")


def test_repository_never_points_the_checker_at_a_local_path():
    """The default base must stay a public site: no localhost, no credentials, no file scheme."""
    assert cl.DEFAULT_BASE.startswith("https://")
    assert "localhost" not in cl.DEFAULT_BASE and "127.0.0.1" not in cl.DEFAULT_BASE
    assert Path(__file__).exists()


def _ignore_file(tmp_path, *lines):
    path = tmp_path / "ignores.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_load_ignores_skips_comments_and_blank_lines(tmp_path):
    path = _ignore_file(
        tmp_path,
        "# documented dead",
        "",
        "https://dead.test/x",
        "  https://dead.test/y  ",
    )
    assert cl.load_ignores([path]) == {"https://dead.test/x", "https://dead.test/y"}


def test_load_ignores_rejects_a_relative_line(tmp_path):
    path = _ignore_file(tmp_path, "not-a-url")
    with pytest.raises(ValueError) as error:
        cl.load_ignores([path])
    assert "not an absolute URL" in str(error.value)


def test_documented_dead_link_is_reported_but_not_fatal():
    html = page("https://dead.test/x")
    fetch = site({BASE + "/": (200, html), "https://dead.test/x": 404})
    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0, ignore={"https://dead.test/x"})
    assert report["ok"] is True
    assert [entry["url"] for entry in report["external"]["ignored"]] == ["https://dead.test/x"]
    assert report["external"]["broken"] == []
    assert report["external"]["stale_ignores"] == []


def test_ignore_that_resolves_again_is_named_stale():
    html = page("https://back.test/x")
    fetch = site({BASE + "/": (200, html), "https://back.test/x": 200})
    report = cl.crawl(BASE, fetch=fetch, external=True, retries=0, ignore={"https://back.test/x"})
    assert report["external"]["stale_ignores"] == ["https://back.test/x"]
    assert any("STALE ignore" in line for line in cl._summary_lines(report))


def test_main_passes_an_ignore_file_through(tmp_path, monkeypatch, capsys):
    ignores = _ignore_file(tmp_path, "https://dead.test/x")
    fetch = site({BASE + "/": (200, page("https://dead.test/x")), "https://dead.test/x": 404})
    monkeypatch.setattr(cl, "http_fetch", _kwargs_tolerant(fetch))
    assert (
        cl.main(["--base", BASE, "--external", "--retries", "0", "--ignore-file", str(ignores)])
        == 0
    )
    assert "1 documented dead" in capsys.readouterr().out


def test_main_rejects_a_bad_ignore_file(tmp_path):
    bad = _ignore_file(tmp_path, "not-a-url")
    with pytest.raises(SystemExit) as exit_info:
        cl.main(["--ignore-file", str(bad)])
    assert exit_info.value.code == 2
    with pytest.raises(SystemExit) as missing:
        cl.main(["--ignore-file", str(tmp_path / "absent.txt")])
    assert missing.value.code == 2
