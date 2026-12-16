"""MkDocs build hooks: inject SoftwareApplication JSON-LD and emit llms-full.txt.

The JSON-LD block gives search engines a machine-readable identity for the
project (name, version read from pyproject, OS, zero price, author link).
``llms-full.txt`` concatenates every Markdown page into one file at the site
root so AI agents can fetch the whole documentation in a single request.
"""

from __future__ import annotations

import json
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
        + _social_meta(kwargs.get("page"), kwargs.get("config"))
    )
    return output.replace("</head>", blob + "</head>", 1)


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
    return None
