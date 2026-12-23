"""Asyncio Gofile client (`AsyncGofile`) with optional HTTP/2 multiplexing.

API calls use `httpx.AsyncClient(http2=True)` when `gofile-tool[http2]` is installed and no
custom proxy or CA bundle is configured; otherwise they use the synchronous `Gofile` transport
through `asyncio.to_thread` so its routing and certificate policy are preserved. Disk and streaming
engines also run through `asyncio.to_thread`.
"""

import asyncio
import os
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any, Optional, Union, cast

from gofile_tool.api import transport as _transport
from gofile_tool.api.management import redact, validate_registration_email
from gofile_tool.api.transport import decode_response
from gofile_tool.client import Gofile
from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code


def _load_httpx() -> Optional[Any]:
    try:
        import httpx
    except ImportError:
        return None
    return httpx


def _api_base() -> str:
    """Return the API base URL from the package, where it stays overridable."""
    return _transport.API


_ACCOUNT_ID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class AsyncGofile:
    """Asynchronous context-managed Gofile SDK client supporting HTTP/2 multiplexing."""

    def __init__(
        self,
        *,
        token: Optional[str] = None,
        timeout: float = 30.0,
        deadline: float = 600.0,
        retries: int = 3,
        auth_mode: str = "auto",
        http2: bool = True,
        **client_kwargs: Any,
    ) -> None:
        self._sync = Gofile(
            token=token,
            timeout=timeout,
            deadline=deadline,
            retries=retries,
            auth_mode=auth_mode,
            **client_kwargs,
        )
        self._timeout = timeout
        self._want_http2 = http2
        self._httpx_client: Optional[Any] = None
        self.http2_enabled = False

    @property
    def sync_client(self) -> Gofile:
        """The synchronous client that performs every transfer."""
        return self._sync

    @property
    def token(self) -> Optional[str]:
        """Account token of the underlying client, if any."""
        return self._sync.token

    async def __aenter__(self) -> "AsyncGofile":
        custom_transport = any(
            getattr(self._sync, name, None) for name in ("proxy", "proxy_prefix", "ca_bundle")
        )
        httpx_mod = _load_httpx() if self._want_http2 and not custom_transport else None
        if httpx_mod is not None:
            try:
                self._httpx_client = httpx_mod.AsyncClient(
                    base_url=_api_base(),
                    http2=True,
                    timeout=self._timeout,
                )
                self.http2_enabled = True
            except Exception:
                self._httpx_client = httpx_mod.AsyncClient(
                    base_url=_api_base(),
                    http2=False,
                    timeout=self._timeout,
                )
                self.http2_enabled = False
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close underlying async HTTP/2 pool and synchronous session pool."""
        if self._httpx_client is not None:
            await self._httpx_client.aclose()
            self._httpx_client = None
        self.http2_enabled = False
        self._sync.close()

    async def request(
        self,
        method: str,
        path: str,
        *,
        website: bool = False,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        auth: bool = True,
    ) -> dict[str, Any]:
        """Execute a JSON API call over HTTP/2 or the synchronous transport.

        Set `auth=False` only for documented unauthenticated bootstrap endpoints such as
        `POST /accounts`. The HTTP/2 path applies the same `retries` budget, backoff, and deadline
        as the synchronous transport, and only to GET: a mutation is never sent twice.
        """
        if self._httpx_client is None or website:
            return await asyncio.to_thread(
                self._sync.request,
                method,
                path,
                website=website,
                params=params,
                json=json_body,
                auth=auth,
            )
        if auth and not self._sync.token:
            await asyncio.to_thread(self._sync.new_account)
        headers = (
            {"Authorization": f"Bearer {self._sync.token}"} if auth and self._sync.token else {}
        )
        httpx_mod = _load_httpx()
        budget = getattr(self._sync, "retries", 0)
        pause = getattr(self._sync, "pause", None)
        end = time.monotonic() + float(getattr(self._sync, "deadline", 600.0))
        attempts = budget + 1 if method.upper() == "GET" else 1
        attempt = 0
        while True:
            retry_after: Optional[str] = None
            try:
                resp = await self._httpx_client.request(
                    method, path, headers=headers, params=params, json=json_body
                )
                retry_after = resp.headers.get("Retry-After")
                return decode_response(resp)
            except Exception as exc:
                if httpx_mod is not None and isinstance(exc, httpx_mod.HTTPError):
                    error = GofileError(
                        "NETWORK_ERROR", "Async HTTP/2 API request failed", retryable=True
                    )
                elif isinstance(exc, GofileError) and exc.retryable:
                    error = exc
                else:
                    raise
            if attempt >= attempts - 1 or pause is None:
                raise error
            await asyncio.to_thread(pause, attempt, end, retry_after)
            attempt += 1

    async def account(self) -> dict[str, Any]:
        """Return full account details while removing token-bearing fields."""
        self._sync.require_owner()
        identity = await self.request("GET", "/accounts/getid")
        identity_data = identity.get("data")
        account_id = identity_data.get("id") if isinstance(identity_data, dict) else None
        if not isinstance(account_id, str) or not _ACCOUNT_ID_PATTERN.fullmatch(account_id):
            raise GofileError("SCHEMA_ERROR", "Account identity response has no valid UUID")
        details = await self.request("GET", "/accounts/" + account_id)
        return cast(dict[str, Any], redact(details))

    async def reset_token(self) -> dict[str, Any]:
        """Invalidate the current owner token immediately; no replacement is issued."""
        self._sync.require_owner()
        identity = await self.request("GET", "/accounts/getid")
        identity_data = identity.get("data")
        account_id = identity_data.get("id") if isinstance(identity_data, dict) else None
        if not isinstance(account_id, str) or not _ACCOUNT_ID_PATTERN.fullmatch(account_id):
            raise GofileError("SCHEMA_ERROR", "Account identity response has no valid UUID")
        result = await self.request("POST", "/accounts/" + account_id + "/resettoken", json_body={})
        return cast(dict[str, Any], redact(result))

    async def create_account(self, email: str) -> dict[str, Any]:
        """Request a passwordless sign-in link for a standard account."""
        address = validate_registration_email(email)
        result = await self.request("POST", "/accounts", auth=False, json_body={"email": address})
        return cast(dict[str, Any], redact(result))

    async def new_account(self) -> bool:
        """Create a guest account and store its token in the underlying client."""
        return await asyncio.to_thread(self._sync.new_account)

    async def servers(self) -> dict[str, Any]:
        """Return currently advertised Gofile storage servers."""
        return await self.request("GET", "/servers")

    async def quota(self) -> dict[str, Any]:
        """Return storage usage and sliding 30-day `ipTraffic` usage summary."""
        return await asyncio.to_thread(self._sync.quota)

    async def manage(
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
        """Run any synchronous SDK management action without blocking the event loop."""
        return await asyncio.to_thread(
            self._sync.manage,
            action,
            target,
            destination=destination,
            value=value,
            attribute=attribute,
            link_id=link_id,
            query=query,
            recursive=recursive,
            password=password,
            created_after=created_after,
            created_before=created_before,
            delete_after_expiry=delete_after_expiry,
        )

    async def walk(self, code: str, password: Optional[str] = None) -> list[dict[str, Any]]:
        """Walk a folder tree and return flat file records without blocking the event loop."""
        return await asyncio.to_thread(self._sync.walk, code, password=password)

    async def rename(self, content_id: str, new_name: str) -> dict[str, Any]:
        """Rename content owned by the configured account."""
        return await self.manage("rename", content_id, value=new_name)

    async def set_attribute(
        self,
        content_id: str,
        attribute: str,
        value: Any,
        *,
        recursive: bool = False,
        delete_after_expiry: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Set an attribute; expiry may opt into recursive deletion after expiry."""
        return await self.manage(
            "set",
            content_id,
            attribute=attribute,
            value=value,
            recursive=recursive,
            delete_after_expiry=delete_after_expiry,
        )

    async def copy(
        self,
        contents_id: str,
        destination_folder_id: str,
        *,
        password: Optional[str] = None,
    ) -> dict[str, Any]:
        """Copy content into an owned destination folder."""
        return await self.manage(
            "copy", contents_id, destination=destination_folder_id, password=password
        )

    async def move(self, contents_id: str, destination_folder_id: str) -> dict[str, Any]:
        """Move owned content into an owned destination folder (Premium-gated upstream)."""
        return await self.manage("move", contents_id, destination=destination_folder_id)

    async def import_content(
        self, contents_id: str, *, password: Optional[str] = None
    ) -> dict[str, Any]:
        """Import shared content into the authenticated account."""
        return await self.manage("import", contents_id, password=password)

    async def search(
        self,
        folder_id: str,
        query: str,
        *,
        password: Optional[str] = None,
        created_after: Optional[int] = None,
        created_before: Optional[int] = None,
    ) -> dict[str, Any]:
        """Search a folder by name or tags, optionally bounded by creation timestamps."""
        return await self.manage(
            "search",
            folder_id,
            query=query,
            password=password,
            created_after=created_after,
            created_before=created_before,
        )

    async def create_direct_link(
        self, content_id: str, options: Optional[Mapping[str, Any]] = None
    ) -> dict[str, Any]:
        """Create a Premium direct link with the supplied restrictions."""
        return await self.manage("direct-link", content_id, value=dict(options or {}))

    async def update_direct_link(
        self, content_id: str, link_id: str, options: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Update restrictions on an existing Premium direct link."""
        return await self.manage("update-link", content_id, link_id=link_id, value=dict(options))

    async def delete_direct_link(self, content_id: str, link_id: str) -> dict[str, Any]:
        """Delete a Premium direct link without deleting its content."""
        return await self.manage("delete-link", content_id, link_id=link_id)

    async def set_public(
        self,
        content_id: Optional[str] = None,
        code: Optional[str] = None,
        parent_id: Optional[str] = None,
        *,
        public: bool = True,
    ) -> bool:
        """Publish owned content or make it private again."""
        return await asyncio.to_thread(
            self._sync.set_public, content_id, code, parent_id, public=public
        )

    async def info(
        self,
        code: str,
        *,
        page: int = 1,
        page_size: int = 100,
        password: Optional[str] = None,
        sort_field: Optional[str] = None,
        sort_direction: Optional[int] = None,
        content_filter: Optional[str] = None,
        max_depth: Optional[int] = None,
    ) -> dict[str, Any]:
        """Return one metadata page with the same listing options as `Gofile.info`."""
        return await asyncio.to_thread(
            self._sync.info,
            code,
            page=page,
            page_size=page_size,
            password=password,
            sort_field=sort_field,
            sort_direction=sort_direction,
            content_filter=content_filter,
            max_depth=max_depth,
        )

    async def mkdir(self, parent_folder_id: str, name: str) -> dict[str, Any]:
        """Create a subfolder inside `parent_folder_id`."""
        self._sync.require_owner()
        return await self.request(
            "POST",
            "/contents/createFolder",
            json_body={"parentFolderId": normalize_code(parent_folder_id), "folderName": name},
        )

    async def delete(self, content_ids: Sequence[str]) -> dict[str, Any]:
        """Delete content owned by the configured account."""
        self._sync.require_owner()
        normalized = [normalize_code(cid) for cid in content_ids]
        if not normalized:
            raise GofileError("INVALID_INPUT", "Content IDs are required")
        result = await self.request(
            "DELETE", "/contents", json_body={"contentsId": ",".join(normalized)}
        )
        data = result.get("data")
        if not isinstance(data, dict) or (
            data
            and any(
                not isinstance(data.get(item), dict) or data[item].get("status") != "ok"
                for item in normalized
            )
        ):
            raise GofileError(
                "PARTIAL_FAILURE", "Delete did not confirm success for every content ID"
            )
        return result

    async def download(
        self,
        code: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Download a file or folder into `outdir` and return one record per file."""
        return await asyncio.to_thread(self._sync.download, code, outdir, **kwargs)

    async def upload(
        self,
        path: Union[str, os.PathLike[str]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Upload one local file and verify its size and MD5 against the pre-upload digest."""
        return await asyncio.to_thread(self._sync.upload, path, **kwargs)

    async def pack_upload(
        self,
        source_path: Union[str, os.PathLike[str]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Split a large file into verified chunks (+ optional RS parity) and upload."""
        return await asyncio.to_thread(self._sync.pack_upload, source_path, **kwargs)

    async def pack_download(
        self,
        code: str,
        outdir: Union[str, os.PathLike[str]] = ".",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Download and reassemble a `.gftpack` folder with Merkle/SHA-256 verification."""
        return await asyncio.to_thread(self._sync.pack_download, code, outdir, **kwargs)

    async def sync_push(
        self,
        source_dir: Union[str, os.PathLike[str]],
        folder_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Incrementally push new/changed local files into `folder_id`."""
        return await asyncio.to_thread(self._sync.sync_push, source_dir, folder_id, **kwargs)

    async def sync_pull(
        self,
        remote_code: str,
        local_dir: Union[str, os.PathLike[str]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Incrementally pull missing remote files from `remote_code` into `local_dir`."""
        return await asyncio.to_thread(self._sync.sync_pull, remote_code, local_dir, **kwargs)

    async def deduplicate(self, folder_id: str, **kwargs: Any) -> dict[str, Any]:
        """Audit (and optionally prune when `apply=True`) duplicate files in `folder_id`."""
        return await asyncio.to_thread(self._sync.dedup, folder_id, **kwargs)
