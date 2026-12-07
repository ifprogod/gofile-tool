"""Describe content metadata, pagination, access gates, and owner-authorized mutations."""

import hashlib
import time
from typing import Any, Optional, Protocol

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, component, normalize_code

MAX_DEPTH = 1024
MAX_PAGES = 1_000_000
MAX_LISTING_DEPTH = 1024
SORT_FIELDS = ("createTime", "name", "size", "downloads", "mimetype")


def validate_listing_options(
    command: str,
    *,
    page: Optional[int] = None,
    page_size: Optional[int] = None,
    sort_field: Optional[str] = None,
    sort_direction: Optional[int] = None,
    content_filter: Optional[str] = None,
    max_depth: Optional[int] = None,
) -> None:
    """Reject invalid or mis-scoped API listing options before side effects."""
    if command != "info" and any(
        option is not None
        for option in (page, page_size, sort_field, sort_direction, content_filter, max_depth)
    ):
        raise GofileError("INVALID_INPUT", "Listing options require info")
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        raise GofileError("INVALID_INPUT", "Invalid pagination")
    if page_size is not None and (
        isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000
    ):
        raise GofileError("INVALID_INPUT", "Invalid pagination")
    if sort_field is not None and (
        not isinstance(sort_field, str) or sort_field not in SORT_FIELDS
    ):
        raise GofileError("INVALID_INPUT", "Invalid listing sort field")
    if sort_direction is not None and (
        isinstance(sort_direction, bool)
        or not isinstance(sort_direction, int)
        or sort_direction not in (-1, 1)
    ):
        raise GofileError("INVALID_INPUT", "Invalid listing sort direction")
    if content_filter is not None and not isinstance(content_filter, str):
        raise GofileError("INVALID_INPUT", "Listing filter must be text")
    if max_depth is not None and (
        isinstance(max_depth, bool)
        or not isinstance(max_depth, int)
        or not 1 <= max_depth <= MAX_LISTING_DEPTH
    ):
        raise GofileError(
            "INVALID_INPUT", f"Listing depth must be between 1 and {MAX_LISTING_DEPTH}"
        )


def _invalid_count(value: object) -> bool:
    return value is not None and (
        isinstance(value, bool) or not isinstance(value, int) or value < 0
    )


def _pagination_terminal(
    j: dict[str, Any], d: dict[str, Any], page: int, seen_count: int, child_count: int
) -> bool:
    metadata = j.get("metadata")
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise GofileError("SCHEMA_ERROR", "Invalid pagination metadata")
    # Prefer service pagination metadata when available; fall back to collection length for legacy
    # responses.
    more = metadata.get("hasNextPage")
    total_pages = metadata.get("totalPages")
    total = metadata.get("totalCount", d.get("childrenCount"))
    # Reject malformed fields instead of treating them as absent, which could silently accept an
    # incomplete legacy page.
    if (
        (more is not None and not isinstance(more, bool))
        or _invalid_count(total_pages)
        or _invalid_count(total)
    ):
        raise GofileError("SCHEMA_ERROR", "Invalid pagination metadata")
    if (
        isinstance(total_pages, int)
        and isinstance(total, int)
        and (page >= total_pages) != (seen_count >= total)
    ):
        raise GofileError("SCHEMA_ERROR", "Contradictory pagination metadata")
    if more is False:
        if (isinstance(total_pages, int) and page < total_pages) or (
            isinstance(total, int) and seen_count < total
        ):
            raise GofileError("SCHEMA_ERROR", "Contradictory pagination metadata")
        return True
    if isinstance(total_pages, int) and page >= total_pages:
        if more is True:
            raise GofileError("SCHEMA_ERROR", "Contradictory pagination metadata")
        return True
    if isinstance(total, int) and seen_count >= total:
        if more is True:
            raise GofileError("SCHEMA_ERROR", "Contradictory pagination metadata")
        return True
    if (
        more is not True
        and not isinstance(total_pages, int)
        and not isinstance(total, int)
        and child_count < 100
    ):
        return True
    return False


class _ContentClient(Protocol):
    """Define attributes supplied by the composed transport and content mixins."""

    token: Optional[str]
    deadline: float

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]: ...

    def info(
        self,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        *,
        _end: Optional[float] = None,
    ) -> dict[str, Any]: ...

    def require_owner(self) -> None: ...


class ContentMixin:
    def info(
        self: _ContentClient,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        *,
        _end: Optional[float] = None,
        sort_field: Optional[str] = None,
        sort_direction: Optional[int] = None,
        content_filter: Optional[str] = None,
        max_depth: Optional[int] = None,
    ) -> dict[str, Any]:
        code = normalize_code(code)
        if page is None or page_size is None:
            raise GofileError("INVALID_INPUT", "Invalid pagination")
        validate_listing_options(
            "info",
            page=page,
            page_size=page_size,
            sort_field=sort_field,
            sort_direction=sort_direction,
            content_filter=content_filter,
            max_depth=max_depth,
        )
        params: dict[str, Any] = dict(
            page=page,
            pageSize=page_size,
            sortField=sort_field if sort_field is not None else "name",
            sortDirection=sort_direction if sort_direction is not None else 1,
        )
        if content_filter is not None:
            params["contentFilter"] = content_filter
        if max_depth is not None:
            params["maxdepth"] = max_depth
        if password is not None:
            params["password"] = hashlib.sha256(password.encode()).hexdigest()
        j = self.request("GET", "/contents/" + code, end=_end, website=True, params=params)
        d = j.get("data")
        if not isinstance(d, dict):
            raise GofileError("SCHEMA_ERROR", "Missing content metadata")
        if d.get("canAccess") is False:
            if d.get("password"):
                raise GofileError("PASSWORD_REQUIRED", "Content requires a valid password")
            if d.get("expire"):
                raise GofileError("CONTENT_EXPIRED", "Content has expired")
            raise GofileError("ACCESS_DENIED", "Content is private or otherwise unavailable")
        if d.get("type") not in ("file", "folder"):
            raise GofileError("SCHEMA_ERROR", "Unknown content type")
        return j

    def walk(
        self: _ContentClient,
        code: str,
        password: Optional[str] = None,
        *,
        _end: Optional[float] = None,
    ) -> list[dict[str, Any]]:
        end = _end if _end is not None else time.monotonic() + self.deadline
        result: list[dict[str, Any]] = []
        folders: set[str] = set()
        guard = NameGuard(self)

        def rec(cid: str, parts: list[str], depth: int = 0) -> None:
            if depth > MAX_DEPTH:
                raise GofileError("SCHEMA_ERROR", "Folder nesting exceeds safety limit")
            if cid in folders:
                raise GofileError("SCHEMA_ERROR", "Folder cycle or duplicate folder ID")
            folders.add(cid)
            seen: set[str] = set()
            for page in range(1, MAX_PAGES + 1):
                j = self.info(cid, page=page, page_size=100, password=password, _end=end)
                d = j["data"]
                if d["type"] == "file":
                    component(d.get("name"))
                    result.append({**d, "_parts": parts})
                    return
                children = d.get("children", {})
                if not isinstance(children, dict):
                    raise GofileError("SCHEMA_ERROR", "Expected children mapping")
                fresh = 0
                for child in children.values():
                    if (
                        not isinstance(child, dict)
                        or not isinstance(child.get("id"), str)
                        or not child["id"]
                    ):
                        raise GofileError("SCHEMA_ERROR", "Child has no ID")
                    if child["id"] in seen:
                        continue
                    seen.add(child["id"])
                    fresh += 1
                    if not guard.allows(child.get("name")):
                        continue
                    if child.get("type") == "folder":
                        rec(child["id"], [*parts, child["name"]], depth + 1)
                    elif child.get("type") == "file":
                        result.append({**child, "_parts": parts})
                    else:
                        raise GofileError("SCHEMA_ERROR", "Unknown child type")
                if _pagination_terminal(j, d, page, len(seen), len(children)):
                    return
                if not children:
                    # Treat this empty page as contradictory because terminal checks exclude valid
                    # empty pages.
                    raise GofileError("SCHEMA_ERROR", "Empty page contradicts pagination metadata")
                if fresh == 0:
                    raise GofileError("SCHEMA_ERROR", "Pagination made no progress")
            raise GofileError("SCHEMA_ERROR", "Pagination safety limit exceeded")

        rec(normalize_code(code), [])
        return result

    def require_owner(self: _ContentClient) -> None:
        if not self.token:
            raise GofileError(
                "AUTH_REQUIRED",
                "An owner token is required; refusing to create a guest for an owner-scoped operation",
            )

    def delete(self: _ContentClient, *ids: Any) -> dict[str, Any]:
        self.require_owner()
        flat_ids: list[Any]
        if len(ids) == 1 and isinstance(ids[0], (list, tuple, set)):
            flat_ids = list(ids[0])
        else:
            flat_ids = list(ids)
        if not flat_ids:
            raise GofileError("INVALID_INPUT", "Content IDs are required")
        normalized_ids = [normalize_code(i) for i in flat_ids]
        result = self.request("DELETE", "/contents", json={"contentsId": ",".join(normalized_ids)})
        data = result.get("data")
        if not isinstance(data, dict) or any(
            not isinstance(data.get(i), dict) or data[i].get("status") != "ok"
            for i in normalized_ids
        ):
            raise GofileError(
                "PARTIAL_FAILURE", "Delete did not confirm success for every content ID"
            )
        return result

    def set_public(
        self: _ContentClient,
        content_id: Optional[str] = None,
        code: Optional[str] = None,
        parent_id: Optional[str] = None,
        *,
        public: bool = True,
    ) -> bool:
        """Publish owned content (`public=True`) or make it private again (`public=False`)."""
        if not isinstance(public, bool):
            raise GofileError("INVALID_INPUT", "public must be a boolean")
        self.require_owner()
        ids = list(dict.fromkeys(i for i in (parent_id, content_id or code) if i))
        if not ids:
            raise GofileError("INVALID_INPUT", "Content ID is required")
        # Preflight the full mutation before publishing any parent or content; otherwise, a later
        # invalid ID could leave an earlier folder public.
        ids = [normalize_code(cid) for cid in ids]
        for cid in ids:
            self.request(
                "PUT",
                "/contents/" + cid + "/update",
                json={"attribute": "public", "attributeValue": public, "recursive": True},
            )
        return public
