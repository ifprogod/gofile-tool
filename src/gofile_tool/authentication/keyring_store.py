"""Optional OS Keychain / SecretService / Windows DPAPI credential integration.

Resolves `SERVICE:ACCOUNT` references via `keyring` when `gofile-tool[keyring]`
is installed, keeping API credentials out of plaintext files and shell history.
"""

import importlib
from typing import Any

from gofile_tool.errors import GofileError


def _keyring_mod() -> Any:
    try:
        return importlib.import_module("keyring")
    except ImportError:
        raise GofileError(
            "INVALID_INPUT",
            "OS keyring support requires `pip install 'gofile-tool[keyring]'`",
        ) from None


def parse_keyring_spec(spec: str) -> tuple[str, str]:
    """Parse `'service:account'` into `(service, account)`."""
    if ":" not in spec:
        raise GofileError(
            "INVALID_INPUT",
            "Keyring reference must use 'service:account' format (e.g. 'gofile-tool:default')",
        )
    service, account = spec.split(":", 1)
    service, account = service.strip(), account.strip()
    if not service or not account:
        raise GofileError("INVALID_INPUT", "Keyring service and account must both be non-empty")
    return service, account


def get_keyring_secret(spec: str) -> str:
    """Retrieve a stored credential from the OS keyring for `spec` (`service:account`)."""
    service, account = parse_keyring_spec(spec)
    kr = _keyring_mod()
    try:
        secret = kr.get_password(service, account)
    except Exception as exc:
        raise GofileError("AUTH_REQUIRED", f"OS keyring lookup failed: {exc}") from None
    if not isinstance(secret, str) or not secret.strip():
        raise GofileError(
            "AUTH_REQUIRED", f"No credential stored in OS keyring for {service}:{account}"
        )
    return secret.strip()


def set_keyring_secret(spec: str, secret: str) -> dict[str, object]:
    """Store `secret` in the OS keyring under `spec` (`service:account`)."""
    service, account = parse_keyring_spec(spec)
    cleaned = secret.strip()
    if not cleaned:
        raise GofileError("INVALID_INPUT", "Credential secret must not be empty")
    kr = _keyring_mod()
    try:
        kr.set_password(service, account, cleaned)
    except Exception as exc:
        raise GofileError("FILESYSTEM_ERROR", f"OS keyring write failed: {exc}") from None
    return {"ok": True, "service": service, "account": account}


def delete_keyring_secret(spec: str) -> dict[str, object]:
    """Remove a credential from the OS keyring under `spec` (`service:account`)."""
    service, account = parse_keyring_spec(spec)
    kr = _keyring_mod()
    try:
        kr.delete_password(service, account)
    except Exception as exc:
        raise GofileError("NOT_FOUND", f"OS keyring delete failed: {exc}") from None
    return {"ok": True, "service": service, "account": account, "deleted": True}
