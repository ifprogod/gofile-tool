"""MkDocs build hooks: inject SoftwareApplication JSON-LD and emit llms-full.txt.

The JSON-LD block gives search engines a machine-readable identity for the
project (name, version read from pyproject, OS, zero price, author link).
``llms-full.txt`` concatenates every Markdown page into one file at the site
root so AI agents can fetch the whole documentation in a single request.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

JSONLD: dict[str, Any] = {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    "name": "gofile-tool",
    "alternateName": ["gft", "gofile_tool"],
    "applicationCategory": "DeveloperApplication",
    "operatingSystem": "Linux, macOS (POSIX)",
    "softwareVersion": "0.2.4",
    "description": (
        "Verified file-transfer CLI, Python SDK and MCP server for Gofile.io: "
        "stable JSON output and exit codes for scripts and AI agents."
    ),
    "url": "https://ifprogod.github.io/gofile-tool/",
    "license": "https://www.apache.org/licenses/LICENSE-2.0",
    "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    "author": {
        "@type": "Person",
        "name": "ifprogod (hieu)",
        "url": "https://github.com/ifprogod",
    },
}


def _software_version() -> str:
    """Read the project version from pyproject.toml so the JSON-LD cannot drift."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def _head_extras(config: Any) -> str:
    """Analytics + Google Search Console meta (env-driven, off by default).

    Repository Actions variables (empty → nothing injected): GTAG_ID,
    PLAUSIBLE_DOMAIN (+ optional PLAUSIBLE_HOST), GSC_TOKEN.
    """

    def _clean(value: str) -> str:
        # Values land inside HTML attributes / JS string literals — keep the
        # safe identifier charset only (alnum, dash, dot, underscore).
        return "".join(ch for ch in value if ch.isalnum() or ch in "-._").strip()

    out: list[str] = []
    gtag = _clean(os.environ.get("GTAG_ID", ""))
    if gtag:
        out.append(
            '<script async src="https://www.googletagmanager.com/gtag/js?id='
            + gtag
            + '"></script>\n'
            "<script>window.dataLayer=window.dataLayer||[];"
            "function gtag(){dataLayer.push(arguments);}"
            'gtag("js",new Date());gtag("config","' + gtag + '");</script>\n'
        )
    plausible = _clean(os.environ.get("PLAUSIBLE_DOMAIN", ""))
    if plausible:
        host = _clean(os.environ.get("PLAUSIBLE_HOST", ""))
        host_url = ("https://" + host) if host else "https://plausible.io"
        out.append(
            '<script defer data-domain="'
            + plausible
            + '" src="'
            + host_url
            + '/js/script.js"></script>\n'
        )
    gsc = _clean(os.environ.get("GSC_TOKEN", ""))
    if gsc:
        out.append('<meta name="google-site-verification" content="' + gsc + '">\n')
    return "".join(out)


def _social_meta(page: Any, config: Any) -> str:
    """Open Graph + Twitter card tags so shared links render a rich preview."""
    import html as _html

    site_url = str(config.get("site_url") or "") if config else ""
    title = _html.escape(str(getattr(page, "title", "") or "gofile-tool"))
    description = _html.escape(
        str(getattr(config, "site_description", "") if config else "")
        or "Verified file-transfer CLI, Python SDK and MCP server for Gofile.io."
    )
    page_url = site_url + str(getattr(page, "url", "") or "") if page else site_url
    image = site_url + "assets/og.png"
    lines = [
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{title}">',
        f'<meta property="og:description" content="{description}">',
        f'<meta property="og:url" content="{page_url}">',
        f'<meta property="og:image" content="{image}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{title}">',
        f'<meta name="twitter:description" content="{description}">',
        f'<meta name="twitter:image" content="{image}">',
    ]
    return "\n".join(lines) + "\n"


def on_post_page(output: str, **kwargs: Any) -> str:
    """Inject JSON-LD and social meta tags before </head> of HTML pages."""
    if "<head>" not in output:
        return output
    payload = dict(JSONLD)
    payload["softwareVersion"] = _software_version()
    blob = (
        '<script type="application/ld+json">'
        + json.dumps(payload, ensure_ascii=False)
        + "</script>\n"
        + _head_extras(kwargs.get("config"))
        + _social_meta(kwargs.get("page"), kwargs.get("config"))
    )
    return output.replace("</head>", blob + "</head>", 1)


def _xml_escape(value: str) -> str:
    """Escape text for XML element content / attributes."""
    import html as _html

    return _html.escape(value, quote=True)


def _git_iso_date(path: Path) -> str:
    """Last commit date of a source file (ISO-8601), empty when untracked."""
    try:
        import subprocess

        proc = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", str(path)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _page_title_and_desc(body: str) -> tuple[str, str]:
    """First heading + first prose paragraph of a Markdown page."""
    title = ""
    desc_lines: list[str] = []
    in_front = False
    in_fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped == "---" and not in_front and not title:
            in_front = True
            continue
        if in_front:
            if stripped == "---":
                in_front = False
            continue
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()
            continue
        if (
            stripped
            and not stripped.startswith(("#", "|", "-", "!", "<", "[", "*"))
            and not stripped.startswith("![]")
        ):
            desc_lines.append(stripped)
        if sum(len(x) for x in desc_lines) > 240:
            break
    desc = " ".join(desc_lines)
    return title, (desc[:297] + "...") if len(desc) > 300 else desc


def _write_feed(docs_dir: Path, site_dir: Path, site_url: str) -> None:
    """Emit a single RSS 2.0 feed.xml covering both languages.

    Hand-rolled instead of mkdocs-rss-plugin: the plugin's configure() runs
    once per language under mkdocs-static-i18n and re-parsing its own
    default_time (already a datetime) raises a warning that aborts --strict.
    """
    import email.utils
    from datetime import datetime

    base = site_url.rstrip("/") + "/"
    items: list[tuple[str, str, str, str]] = []  # (date, title, url, desc)
    for md in sorted(docs_dir.rglob("*.md")):
        if md.name == "README.md":
            continue
        rel = md.relative_to(docs_dir).as_posix()
        date = _git_iso_date(md)
        if not date:
            continue  # uncommitted page — skip until it lands on the default branch
        body = md.read_text(encoding="utf-8")
        title, desc = _page_title_and_desc(body)
        title = title or "gofile-tool"
        desc = desc or "gofile-tool documentation"
        if rel.endswith(".vi.md"):
            url = base + "vi/" + rel[: -len(".vi.md")] + "/"
        elif rel.endswith(".en.md"):
            url = base + rel[: -len(".en.md")] + "/"
        else:
            url = base + rel[: -len(".md")] + "/"
        items.append((date, title, url, desc))
    items.sort(key=lambda x: x[0], reverse=True)

    def rfc822(iso: str) -> str:
        try:
            parsed = datetime.fromisoformat(iso)
        except ValueError:
            return ""
        return email.utils.format_datetime(parsed)

    now = email.utils.formatdate(localtime=False, usegmt=True)
    entries: list[str] = []
    for date, title, url, desc in items:
        pub = rfc822(date)
        if not pub:
            continue
        entries.append(
            "  <item>\n"
            f"    <title>{_xml_escape(title)}</title>\n"
            f"    <link>{url}</link>\n"
            f'    <guid isPermaLink="true">{url}</guid>\n'
            f"    <pubDate>{pub}</pubDate>\n"
            f"    <description>{_xml_escape(desc)}</description>\n"
            "  </item>"
        )
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>gofile-tool</title>\n"
        f"    <link>{base}</link>\n"
        "    <description>Verified file-transfer CLI, Python SDK and MCP server "
        "for Gofile.io — documentation updates.</description>\n"
        "    <language>en</language>\n"
        f"    <lastBuildDate>{now}</lastBuildDate>\n"
        + "\n".join(entries)
        + "\n  </channel>\n</rss>\n"
    )
    (site_dir / "feed.xml").write_text(feed, encoding="utf-8")


def _write_sitemap(site_dir: Path, site_url: str) -> None:
    """Emit sitemap.xml from the built HTML pages (no extra plugin needed)."""
    base = site_url.rstrip("/") + "/"
    urls: list[str] = []
    for html in sorted(site_dir.rglob("*.html")):
        rel = html.relative_to(site_dir).as_posix()
        loc = base + ("" if rel == "index.html" else rel.removesuffix("index.html"))
        urls.append(f"  <url><loc>{loc}</loc></url>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    (site_dir / "sitemap.xml").write_text(xml, encoding="utf-8")


def on_post_build(config: Any, **kwargs: Any) -> str | None:
    """Write llms-full.txt and sitemap.xml to the site root."""
    docs_dir = Path(config["docs_dir"])
    site_dir = Path(config["site_dir"])
    parts: list[str] = []
    for path in sorted(docs_dir.rglob("*.md")):
        relative = path.relative_to(docs_dir).as_posix()
        body = path.read_text(encoding="utf-8")
        parts.append(f"\n\n<!-- source: docs/{relative} -->\n\n{body.strip()}\n")
    (site_dir / "llms-full.txt").write_text(
        "# gofile-tool — full documentation\n" + "".join(parts), encoding="utf-8"
    )
    site_url = str(config.get("site_url") or "")
    if site_url:
        _write_sitemap(site_dir, site_url)
        _write_feed(docs_dir, site_dir, site_url)
    return None
