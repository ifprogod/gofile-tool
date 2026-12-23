"""Account, content, and direct-link operations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from gofile_tool.api.quota import compute_quota

from .protocol import _OpsClient


class ContentOps:
    """Account, content, and direct-link operations."""

    def account(self: _OpsClient) -> dict[str, Any]:
        """Return account metadata for the configured owner token."""
        return self.manage("account")

    def reset_token(self: _OpsClient) -> dict[str, Any]:
        """Invalidate the current owner token immediately; no replacement is issued."""
        return self.manage("reset-token")

    def create_account(self: _OpsClient, email: str) -> dict[str, Any]:
        """Request a passwordless sign-in link for a standard account via the public API."""
        return self.manage("register", value=email)

    def quota(self: _OpsClient) -> dict[str, Any]:
        """Return storage usage and sliding 30-day `ipTraffic` usage summary."""
        return compute_quota(self)

    def servers(self: _OpsClient) -> dict[str, Any]:
        """Return currently advertised Gofile storage servers."""
        return self.manage("servers")

    def mkdir(self: _OpsClient, parent_folder_id: str, name: str) -> dict[str, Any]:
        """Create a subfolder inside `parent_folder_id`."""
        return self.manage("mkdir", parent_folder_id, value=name)

    def rename(self: _OpsClient, content_id: str, new_name: str) -> dict[str, Any]:
        """Rename owned folder or file `content_id` to `new_name`."""
        return self.manage("rename", content_id, value=new_name)

    def set_attribute(
        self: _OpsClient,
        content_id: str,
        attribute: str,
        value: Any,
        *,
        recursive: bool = False,
        delete_after_expiry: bool | None = None,
    ) -> dict[str, Any]:
        """Set a content attribute; expiry may opt into deletion after access expires."""
        return self.manage(
            "set",
            content_id,
            attribute=attribute,
            value=value,
            recursive=recursive,
            delete_after_expiry=delete_after_expiry,
        )

    def copy(
        self: _OpsClient,
        contents_id: str,
        destination_folder_id: str,
        *,
        password: str | None = None,
    ) -> dict[str, Any]:
        """Copy content into `destination_folder_id`."""
        return self.manage(
            "copy", contents_id, destination=destination_folder_id, password=password
        )

    def move(self: _OpsClient, contents_id: str, destination_folder_id: str) -> dict[str, Any]:
        """Move owned content into `destination_folder_id`."""
        return self.manage("move", contents_id, destination=destination_folder_id)

    def import_content(
        self: _OpsClient, contents_id: str, *, password: str | None = None
    ) -> dict[str, Any]:
        """Import shared content into the authenticated account."""
        return self.manage("import", contents_id, password=password)

    def search(
        self: _OpsClient,
        folder_id: str,
        query: str,
        *,
        password: str | None = None,
        created_after: int | None = None,
        created_before: int | None = None,
    ) -> dict[str, Any]:
        """Search within `folder_id`."""
        return self.manage(
            "search",
            folder_id,
            query=query,
            password=password,
            created_after=created_after,
            created_before=created_before,
        )

    def create_direct_link(
        self: _OpsClient, content_id: str, options: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Create a direct link on `content_id`."""
        return self.manage("direct-link", content_id, value=dict(options or {}))

    def update_direct_link(
        self: _OpsClient, content_id: str, link_id: str, options: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Update direct link `link_id` on `content_id`."""
        return self.manage("update-link", content_id, link_id=link_id, value=dict(options))

    def delete_direct_link(self: _OpsClient, content_id: str, link_id: str) -> dict[str, Any]:
        """Delete direct link `link_id` on `content_id`."""
        return self.manage("delete-link", content_id, link_id=link_id)
