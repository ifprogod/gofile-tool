"""Listing bounds, option validation, and pagination termination."""

from typing import Any, Optional, Protocol

from gofile_tool.errors import GofileError

MAX_DEPTH = 1024


MAX_PAGES = 1_000_000


MAX_LISTING_DEPTH = 16


SORT_FIELDS = ("createTime", "name", "size", "downloads", "mimetype")


def _validate_listing_scope(
    command: str,
    page: Optional[int],
    page_size: Optional[int],
    sort_field: Optional[str],
    sort_direction: Optional[int],
    content_filter: Optional[str],
    max_depth: Optional[int],
) -> None:
    """Reject listing options on commands that do not accept them."""
    if command != "info" and any(
        option is not None
        for option in (page, page_size, sort_field, sort_direction, content_filter, max_depth)
    ):
        raise GofileError("INVALID_INPUT", "Listing options require info")


def _validate_listing_pagination(page: Optional[int], page_size: Optional[int]) -> None:
    """Validate page and page_size bounds."""
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        raise GofileError("INVALID_INPUT", "Invalid pagination")
    if page_size is not None and (
        isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000
    ):
        raise GofileError("INVALID_INPUT", "Invalid pagination")


def _validate_listing_values(
    page: Optional[int],
    page_size: Optional[int],
    sort_field: Optional[str],
    sort_direction: Optional[int],
    content_filter: Optional[str],
    max_depth: Optional[int],
) -> None:
    """Validate each listing option against its own bounds."""
    _validate_listing_pagination(page, page_size)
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
    _validate_listing_scope(
        command, page, page_size, sort_field, sort_direction, content_filter, max_depth
    )
    _validate_listing_values(page, page_size, sort_field, sort_direction, content_filter, max_depth)


def _invalid_count(value: object) -> bool:
    return value is not None and (
        isinstance(value, bool) or not isinstance(value, int) or value < 0
    )


def _pagination_metadata(j: dict[str, Any], d: dict[str, Any]) -> tuple[Any, Any, Any]:
    """Extract and validate pagination metadata; return `(more, total_pages, total)`."""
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
    # Reject malformed fields; treating them as absent could silently accept an incomplete legacy
    # page.
    if (
        (more is not None and not isinstance(more, bool))
        or _invalid_count(total_pages)
        or _invalid_count(total)
    ):
        raise GofileError("SCHEMA_ERROR", "Invalid pagination metadata")
    return more, total_pages, total


def _pagination_terminal(
    j: dict[str, Any], d: dict[str, Any], page: int, seen_count: int, child_count: int
) -> bool:
    more, total_pages, total = _pagination_metadata(j, d)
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

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        """Send one API request and return its decoded JSON payload."""
        ...

    def info(
        self,
        code: str,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        *,
        _end: Optional[float] = None,
    ) -> dict[str, Any]:
        """Return one page of the folder listing for `code`."""
        ...

    def require_owner(self) -> None:
        """Raise `AUTH_REQUIRED` unless the client holds an owner token."""
        ...
