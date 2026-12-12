"""WebDAV storage plugin using only the core HTTP dependency."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote, unquote, urlsplit

import requests
from defusedxml import ElementTree

from gofile_tool.errors import GofileError
from gofile_tool.storage.base import (
    atomic_publish,
    clean_key,
    regular_source,
    sha256_file,
    temporary_sibling,
)
from gofile_tool.transfers.fetch import transient_status_error


def _local_name(tag: str) -> str:
    """Return an XML tag name without its namespace."""
    return tag.rsplit("}", 1)[-1]


class WebDAVStorage:
    """Storage plugin backed by one WebDAV collection."""

    name = "webdav"

    def __init__(
        self,
        base_url: str,
        *,
        username: Optional[str] = None,
        password: Optional[str] = None,
        session: Optional[Any] = None,
        timeout: float = 60,
    ) -> None:
        if not base_url.startswith(("https://", "http://")):
            raise GofileError("INVALID_INPUT", "WebDAV base URL must be HTTP(S)")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._owns_session = session is None
        self.session = session or requests.Session()
        if username is not None:
            self.session.auth = (username, password or "")

    def close(self) -> None:
        """Close a session created here; an injected session stays caller-owned."""
        if self._owns_session:
            self.session.close()

    def _url(self, key: str) -> str:
        return f"{self.base_url}/{quote(clean_key(key), safe='/')}"

    @staticmethod
    def _call(action: str, operation: Callable[[], Any]) -> Any:
        try:
            return operation()
        except GofileError:
            raise
        except Exception as exc:
            raise GofileError("NETWORK_ERROR", f"WebDAV {action} failed") from exc

    def _href_key(self, href: str) -> Optional[str]:
        """Map a PROPFIND href to a key relative to the base collection.

        Hrefs are percent-encoded and may be absolute URLs or absolute paths, so the base path is
        stripped after decoding. A href outside the base collection maps to `None` instead of being
        mistaken for an object key.
        """
        try:
            path = unquote(urlsplit(href).path)
        except ValueError:
            return None
        base = unquote(urlsplit(self.base_url).path).rstrip("/")
        if base and not path.startswith(base + "/"):
            return None
        # Collection hrefs end in "/": the key never does.
        return path[len(base) :].strip("/")

    def _propfind(self, key: str) -> list[tuple[str, bool]]:
        """Return `(key, is_collection)` entries for one collection level (`Depth: 1`)."""
        url = self._url(key) if key else self.base_url + "/"
        response = self._call(
            "list",
            lambda: self.session.request(
                "PROPFIND", url, headers={"Depth": "1"}, timeout=self.timeout
            ),
        )
        if response.status_code not in (200, 207):
            raise transient_status_error(response.status_code, "WebDAV PROPFIND")
        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError:
            raise GofileError("SCHEMA_ERROR", "WebDAV returned malformed XML") from None
        entries: list[tuple[str, bool]] = []
        for node in root.iter():
            if _local_name(node.tag) != "response":
                continue
            href = ""
            for child in node:
                if _local_name(child.tag) == "href" and child.text:
                    href = child.text
                    break
            mapped = self._href_key(href) if href else None
            if mapped is None:
                continue
            is_collection = any(_local_name(item.tag) == "collection" for item in node.iter())
            entries.append((mapped, is_collection))
        return entries

    @staticmethod
    def _copy(response: Any, stream: Any) -> None:
        for chunk in response.iter_content(1 << 20):
            if chunk:
                stream.write(chunk)
        stream.flush()
        os.fsync(stream.fileno())

    def upload(self, source: Path, key: str) -> dict[str, Any]:
        """Upload `source` to `key` with one `PUT` and return its metadata."""
        src = regular_source(source)
        with open(src, "rb") as stream:
            response = self._call(
                "upload",
                lambda: self.session.put(self._url(key), data=stream, timeout=self.timeout),
            )
        if response.status_code not in (200, 201, 204):
            raise transient_status_error(response.status_code, "WebDAV PUT")
        return {
            "ok": True,
            "key": clean_key(key),
            "size": src.stat().st_size,
            "sha256": sha256_file(src),
        }

    def download(self, key: str, destination: Path) -> dict[str, Any]:
        """Download `key` to `destination` through a temporary file."""
        response = self._call(
            "download", lambda: self.session.get(self._url(key), stream=True, timeout=self.timeout)
        )
        if response.status_code != 200:
            response.close()
            raise transient_status_error(response.status_code, "WebDAV GET")
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = temporary_sibling(target)
        try:
            with open(temporary, "xb") as stream:
                self._call("download", lambda: self._copy(response, stream))
            atomic_publish(temporary, target, overwrite=True)
        finally:
            temporary.unlink(missing_ok=True)
            response.close()
        return {
            "ok": True,
            "key": clean_key(key),
            "path": str(target),
            "sha256": sha256_file(target),
        }

    def list(self, prefix: str = "") -> list[str]:
        """Return every object key below `prefix`, recursively, as full keys.

        Depth-1 basenames are not keys: retention pruning would delete the wrong
        objects, and the collection's own href would make a job delete its whole
        backup collection. Each level is walked with `Depth: 1` so servers that
        refuse `Depth: infinity` keep working.
        """
        normalized = clean_key(prefix) if prefix else ""
        found: list[str] = []
        seen: set[str] = set()
        queue: list[str] = [normalized]
        while queue:
            current = queue.pop(0)
            try:
                entries = self._propfind(current)
            except GofileError as exc:
                if exc.code != "NOT_FOUND":
                    raise
                continue  # a missing prefix, or a collection removed mid-walk, lists as empty
            if len(entries) == 1 and entries[0] == (current, False):
                found.append(current)  # the prefix names one object
                continue
            for key, is_collection in entries:
                if key == current or key in seen:
                    continue
                if current and not key.startswith(current + "/"):
                    continue  # never leak keys from a sibling collection
                seen.add(key)
                if is_collection:
                    queue.append(key)
                else:
                    found.append(key)
        return sorted(found)

    def delete(self, key: str) -> None:
        """Delete `key`; an already missing object is accepted."""
        response = self._call(
            "delete", lambda: self.session.delete(self._url(key), timeout=self.timeout)
        )
        if response.status_code not in (200, 202, 204, 404):
            raise transient_status_error(response.status_code, "WebDAV DELETE")

    def exists(self, key: str) -> bool:
        """Report whether `key` exists; a failing server is an error, not absence."""
        response = self._call(
            "stat", lambda: self.session.head(self._url(key), timeout=self.timeout)
        )
        status = response.status_code
        if status in (200, 204):
            return True
        if status in (404, 410):
            return False
        # A refused or failing server must not look like a missing object.
        raise transient_status_error(status, "WebDAV HEAD")
