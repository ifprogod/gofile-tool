"""Bounded XML codec for the WebDAV and S3 gateways: a serializer plus a tag extractor.

It avoids `xml.etree`/`expat` DTD processing and rejects `<!DOCTYPE` and `<!ENTITY` declarations in
untrusted request payloads, so the "codec" here is deliberately narrow: it encodes the responses the
gateways emit and decodes only the tagged values they need back from clients.
"""

import re
from functools import lru_cache
from html import unescape

from gofile_tool.errors import GofileError

MAX_XML_BYTES = 1 * 1024 * 1024


def xml_esc(text: object) -> str:
    """Escape `&`, `<`, `>`, `\"`, and `'` for safe XML element/attribute inclusion."""
    s = str(text)
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


@lru_cache(maxsize=64)
def _tag_pattern(local_tag: str) -> re.Pattern[str]:
    escaped = re.escape(local_tag)
    return re.compile(
        rf"<(?:[A-Za-z0-9_-]+:)?{escaped}(?:\s[^>]*)?>(.*?)</(?:[A-Za-z0-9_-]+:)?{escaped}>",
        re.DOTALL,
    )


def extract_xml_tags(raw_xml: bytes, local_tag: str) -> list[str]:
    """Safely extract text content of `<local_tag>...</local_tag>` (ignoring namespace prefixes)."""
    if len(raw_xml) > MAX_XML_BYTES:
        raise GofileError("INVALID_INPUT", "XML request body exceeds 1 MiB limit")
    try:
        text = raw_xml.decode("utf-8")
    except UnicodeDecodeError:
        raise GofileError("INVALID_INPUT", "XML request body must be valid UTF-8") from None
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise GofileError("INVALID_INPUT", "XML DTD and entity declarations are forbidden")
    pattern = _tag_pattern(local_tag)
    return [unescape(m.group(1).strip()) for m in pattern.finditer(text)]
