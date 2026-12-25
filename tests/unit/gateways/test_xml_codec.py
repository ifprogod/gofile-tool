"""XML escaping and text extraction in the minimal WebDAV XML reader."""

from __future__ import annotations

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.gateways import xml_codec


def test_xml_mini_escaping_and_extraction() -> None:
    assert xml_codec.xml_esc("a&b<c>d\"e'f") == "a&amp;b&lt;c&gt;d&quot;e&apos;f"
    assert xml_codec.xml_esc(42) == "42"

    raw = b'<d:propfind xmlns:d="DAV:"><d:displayname>file.txt</d:displayname></d:propfind>'
    assert xml_codec.extract_xml_tags(raw, "displayname") == ["file.txt"]
    assert xml_codec.extract_xml_tags(raw, "missing") == []

    with pytest.raises(GofileError, match="exceeds 1 MiB"):
        xml_codec.extract_xml_tags(b"x" * (xml_codec.MAX_XML_BYTES + 1), "a")

    with pytest.raises(GofileError, match="valid UTF-8"):
        xml_codec.extract_xml_tags(b"\xff\xfe\x00", "a")

    with pytest.raises(GofileError, match="DTD and entity"):
        xml_codec.extract_xml_tags(b"<!DOCTYPE x><a>1</a>", "a")
    with pytest.raises(GofileError, match="DTD and entity"):
        xml_codec.extract_xml_tags(b"<!ENTITY x><a>1</a>", "a")

    # Namespace prefixes are ignored and entities are unescaped.
    assert xml_codec.extract_xml_tags(b"<ns:tag attr='1'>a &amp; b</ns:tag>", "tag") == ["a & b"]
    assert xml_codec.extract_xml_tags(b"<tag>a</tag><tag>b</tag>", "tag") == ["a", "b"]
