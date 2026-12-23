"""Owner-scoped management API operations on the shared transport.

Premium gates are server-authoritative, and mutations are never replayed automatically.
"""

import hashlib
import re
from typing import Any, Optional, Protocol, cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code

OPERATIONS = {
    "account": ("GET", "/accounts/getid", ()),
    "reset-token": ("POST", "/accounts/{accountId}/resettoken", ()),
    "servers": ("GET", "/servers", ()),
    "register": ("POST", "/accounts", ("value",)),
    "mkdir": ("POST", "/contents/createFolder", ("target", "value")),
    "rename": ("PUT", "/contents/{target}/update", ("target", "value")),
    "set": ("PUT", "/contents/{target}/update", ("target", "attribute", "value")),
    "copy": ("POST", "/contents/copy", ("target", "destination")),
    "move": ("PUT", "/contents/move", ("target", "destination")),
    "import": ("POST", "/contents/import", ("target",)),
    "search": ("GET", "/contents/search", ("target", "query")),
    "direct-link": ("POST", "/contents/{target}/directlinks", ("target", "value")),
    "update-link": (
        "PUT",
        "/contents/{target}/directlinks/{link_id}",
        ("target", "link_id", "value"),
    ),
    "delete-link": ("DELETE", "/contents/{target}/directlinks/{link_id}", ("target", "link_id")),
    "restore": ("POST", "/contents/restore", ("target",)),
    "empty-recycle": ("DELETE", "/contents/recycle", ()),
}
ATTRIBUTES = {"name", "public", "password", "expiry", "tags", "description", "modTime"}
SECRET_FIELDS = {"token", "_token", "password", "authorization", "auth", "cookie", "secret"}


def validate_registration_email(value: Any) -> str:
    """Bound and sanity-check an email before requesting a passwordless sign-in link."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 254
        or value != value.strip()
        or "@" not in value
        or any(
            character.isspace() or ord(character) < 33 or ord(character) == 127
            for character in value
        )
    ):
        raise GofileError(
            "INVALID_INPUT", "A valid email address of at most 254 characters is required"
        )
    return value


def redact(value: Any) -> Any:
    """Remove credential-bearing fields without modifying the caller's object."""
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if k.lower() not in SECRET_FIELDS}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _account_uuid(identity: Any) -> str:
    """Return the account UUID from a `/accounts/getid` payload or raise `SCHEMA_ERROR`."""
    account_id = identity.get("id") if isinstance(identity, dict) else None
    if not isinstance(account_id, str) or not re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        account_id,
    ):
        raise GofileError("SCHEMA_ERROR", "Account identity response has no valid UUID")
    return account_id


def validate_search_bounds(
    action: str, created_after: Optional[int], created_before: Optional[int]
) -> None:
    """Reject invalid or search-only filters before local or remote side effects."""
    if action != "search" and (created_after is not None or created_before is not None):
        raise GofileError("INVALID_INPUT", "Creation time filters require search")
    for bound in (created_after, created_before):
        if bound is not None and (
            isinstance(bound, bool) or not isinstance(bound, int) or bound < 0
        ):
            raise GofileError(
                "INVALID_INPUT", "Creation time filters must be non-negative integers"
            )
    if created_after is not None and created_before is not None and created_after > created_before:
        raise GofileError("INVALID_INPUT", "Creation time range is reversed")


def _set_attribute_payload(
    action: str,
    attribute: Optional[str],
    value: Any,
    recursive: bool,
    delete_after_expiry: Optional[bool],
) -> dict[str, Any]:
    """Build the payload for a rename/set attribute action."""
    attribute = "name" if action == "rename" else attribute
    if attribute not in ATTRIBUTES:
        raise GofileError("INVALID_INPUT", "Unsupported content attribute")
    if attribute == "name":
        if not isinstance(value, str):
            raise GofileError(
                "INVALID_INPUT",
                """name value must be a JSON string (Example: --value '"new name"')""",
            )
        component(value)
    payload: dict[str, Any] = {
        "attribute": attribute,
        "attributeValue": value,
        "recursive": recursive,
    }
    if delete_after_expiry is not None:
        if action != "set" or attribute != "expiry" or type(delete_after_expiry) is not bool:
            raise GofileError(
                "INVALID_INPUT",
                "delete_after_expiry requires a boolean expiry attribute update",
            )
        payload["deleteAfterExpiry"] = delete_after_expiry
    return payload


def _action_payload(
    action: str,
    *,
    target: Optional[str],
    destination: Optional[str],
    value: Any,
    attribute: Optional[str],
    query: Optional[str],
    recursive: bool,
    delete_after_expiry: Optional[bool],
    created_after: Optional[int],
    created_before: Optional[int],
) -> dict[str, Any]:
    """Dispatch one management action to its payload shape."""
    payload: dict[str, Any] = {}
    if action == "register":
        payload = {"email": validate_registration_email(value)}
    elif action == "mkdir":
        if not isinstance(value, str):
            raise GofileError(
                "INVALID_INPUT",
                """mkdir value must be a JSON string folder name (Example: --value '"folder name"')""",
            )
        payload = {"parentFolderId": target, "folderName": component(value), "public": False}
    elif action in ("rename", "set"):
        payload = _set_attribute_payload(action, attribute, value, recursive, delete_after_expiry)
    elif action in ("copy", "move"):
        payload = {"contentsId": target, "folderId": destination}
    elif action in ("import", "restore"):
        payload = {"contentsId": target}
    elif action == "search":
        payload = {"contentId": target, "searchedString": query}
        if created_after is not None:
            payload["createTimeFrom"] = created_after
        if created_before is not None:
            payload["createTimeTo"] = created_before
    elif action in ("direct-link", "update-link"):
        if not isinstance(value, dict):
            raise GofileError("INVALID_INPUT", "Direct-link options must be a JSON object")
        payload = value
    return payload


def _build_payload(
    action: str,
    *,
    target: Optional[str],
    destination: Optional[str],
    value: Any,
    attribute: Optional[str],
    query: Optional[str],
    recursive: bool,
    password: Optional[str],
    created_after: Optional[int],
    created_before: Optional[int],
    delete_after_expiry: Optional[bool],
) -> dict[str, Any]:
    """Build the service payload for a validated management action."""
    if delete_after_expiry is not None and action != "set":
        raise GofileError("INVALID_INPUT", "delete_after_expiry requires the set action")
    payload = _action_payload(
        action,
        target=target,
        destination=destination,
        value=value,
        attribute=attribute,
        query=query,
        recursive=recursive,
        delete_after_expiry=delete_after_expiry,
        created_after=created_after,
        created_before=created_before,
    )
    if action in ("copy", "import", "search") and password is not None:
        if not isinstance(password, str):
            raise GofileError("INVALID_INPUT", "Folder password must be a string")
        payload["password"] = hashlib.sha256(password.encode()).hexdigest()
    return payload


class _ManagementClient(Protocol):
    """Describe the transport and owner checks supplied by the composed client."""

    def require_owner(self) -> None:
        """Raise `AUTH_REQUIRED` unless the client holds an owner token."""

    def request(self, method: str, path: str, *, auth: bool, **kwargs: Any) -> dict[str, Any]:
        """Send one API request and return the decoded `data` payload."""


class ManagementMixin:
    """Provide account and content operations after explicit owner authorization."""

    def manage(
        self: _ManagementClient,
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
        if action not in OPERATIONS:
            raise GofileError("INVALID_INPUT", "Unknown management operation")
        validate_search_bounds(action, created_after, created_before)
        method, path, required = OPERATIONS[action]
        arguments: dict[str, Optional[str]] = {
            "target": target,
            "destination": destination,
            "value": value,
            "attribute": attribute,
            "link_id": link_id,
            "query": query,
        }
        for field in required:
            if arguments[field] is None:
                raise GofileError("INVALID_INPUT", f"{action} requires {field}")
        if action not in {"servers", "register"}:
            self.require_owner()
        if action == "account":
            identity = self.request("GET", path, auth=True).get("data")
            details = self.request("GET", "/accounts/" + _account_uuid(identity), auth=True)
            return cast(dict[str, Any], redact(details))
        if action == "reset-token":
            # `POST /accounts/{accountId}/resettoken` invalidates the current token
            # immediately and returns no replacement; resolve the account id first.
            identity = self.request("GET", "/accounts/getid", auth=True).get("data")
            account_id = _account_uuid(identity)
            result = self.request(
                "POST", "/accounts/" + account_id + "/resettoken", auth=True, json={}
            )
            return cast(dict[str, Any], redact(result))
        for field in ("target", "destination", "link_id"):
            if arguments[field] is not None:
                arguments[field] = normalize_code(arguments[field])
        path = path.format(**arguments)
        target, destination = arguments["target"], arguments["destination"]
        payload = _build_payload(
            action,
            target=target,
            destination=destination,
            value=value,
            attribute=attribute,
            query=query,
            recursive=recursive,
            password=password,
            created_after=created_after,
            created_before=created_before,
            delete_after_expiry=delete_after_expiry,
        )
        key = "params" if method == "GET" else "json"
        result = self.request(
            method, path, auth=action not in {"servers", "register"}, **{key: payload}
        )
        if method != "GET" and isinstance(result.get("data"), dict):
            for item in result["data"].values():
                if isinstance(item, dict) and str(item.get("status", "")).startswith("error-"):
                    raise GofileError(
                        "PARTIAL_FAILURE", "Management operation contains a failed item"
                    )
        # Preserve the outer JSON mapping in the annotation; do not treat this cast as validation
        # of dynamic values.
        return cast(dict[str, Any], redact(result))
