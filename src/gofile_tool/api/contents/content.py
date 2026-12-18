"""Content metadata, recursive walk, ownership, and visibility operations."""

import hashlib
import time
from typing import Any, Optional

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import NameGuard, component, normalize_code

from .options import (
    MAX_DEPTH,
    MAX_PAGES,
    _ContentClient,
    _pagination_terminal,
    validate_listing_options,
)


class ContentMixin:
    """List content metadata, walk folder trees, and manage ownership and visibility."""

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
        """Return one page of the folder listing for `code`."""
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
        params: dict[str, Any] = {
            "page": page,
            "pageSize": page_size,
            "sortField": sort_field if sort_field is not None else "name",
            "sortDirection": sort_direction if sort_direction is not None else 1,
        }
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
        """Return every file below `code` as flat records with relative paths."""
        end = _end if _end is not None else time.monotonic() + self.deadline
        result: list[dict[str, Any]] = []
        folders: set[str] = set()
        guard = NameGuard(self)

        def rec(cid: str, parts: list[str], depth: int = 0) -> None:
            """Record every file below folder `cid` under `parts`, recursing into its subfolders."""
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
        """Raise `AUTH_REQUIRED` unless the client holds an owner token."""
        if not self.token:
            raise GofileError(
                "AUTH_REQUIRED",
                "An owner token is required; refusing to create a guest for an owner-scoped operation",
            )

    def delete(self: _ContentClient, *ids: Any) -> dict[str, Any]:
        """Delete the given content ids (owner token required)."""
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
        # The public API documents `{status: "ok", data: {}}` for successful deletes. Some
        # deployments also return per-ID outcomes; when they do, require an explicit success for
        # every requested ID rather than mistaking a partial map for a complete delete.
        if not isinstance(data, dict) or (
            data
            and any(
                not isinstance(data.get(i), dict) or data[i].get("status") != "ok"
                for i in normalized_ids
            )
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
        # Preflight every ID before publishing any parent or content, so a later invalid ID cannot
        # leave an earlier folder public.
        ids = [normalize_code(cid) for cid in ids]
        for cid in ids:
            self.request(
                "PUT",
                "/contents/" + cid + "/update",
                json={"attribute": "public", "attributeValue": public, "recursive": True},
            )
        return public
