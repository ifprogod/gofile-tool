"""Structural type of the client members used by the `Gofile` method mixins."""

from typing import Any, Optional, Protocol


class _OpsClient(Protocol):
    """Client surface the themed mixins rely on."""

    def manage(
        self,
        action: str,
        target: Optional[str] = None,
        *,
        destination: Optional[str] = None,
        value: Any = None,
        attribute: Optional[str] = None,
        link_id: Optional[str] = None,
        query: Optional[str] = None,
        recursive: bool = False,
        password: Optional[str] = None,
        created_after: Optional[int] = None,
        created_before: Optional[int] = None,
        delete_after_expiry: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Run one management operation by name, validating its required arguments."""
