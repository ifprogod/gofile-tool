"""Define structured API/transfer failures and map them to stable CLI exit codes."""

import re
from typing import Optional, TypedDict


class GofileErrorData(TypedDict):
    """Serialized form of a `GofileError` in JSON envelopes."""

    code: str
    message: str
    retryable: bool
    http_status: Optional[int]
    api_status: Optional[str]
    suggestion: Optional[str]


class GofileError(Exception):
    """Structured failure with a stable code, retry flag, and CLI exit code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        http_status: Optional[int] = None,
        api_status: Optional[str] = None,
        suggestion: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.code, self.retryable = code, retryable
        self.http_status, self.api_status = http_status, api_status
        # A precise next step beats the code-wide hint; keep it fixed text, never caller detail.
        self.suggestion = suggestion

    def as_dict(self) -> GofileErrorData:
        """Return the JSON-serializable form of the error with a translated message."""
        from gofile_tool.i18n import translate
        from gofile_tool.suggestions import suggestion_for

        return {
            "code": self.code,
            "message": translate(str(self)),
            "retryable": self.retryable,
            "http_status": self.http_status,
            "api_status": self.api_status,
            "suggestion": self.suggestion or suggestion_for(self.code),
        }

    @property
    def exit_code(self) -> int:
        """Return the stable CLI exit code for this error code."""
        if self.code == "CANCELLED":
            return 130
        if self.code in ("INVALID_INPUT", "UNSAFE_PATH", "COLLISION"):
            return 2
        if self.code in (
            "ACCESS_DENIED",
            "PREMIUM_REQUIRED",
            "AUTH_REQUIRED",
            "NOT_FOUND",
            "PASSWORD_REQUIRED",
            "CONTENT_EXPIRED",
            "CONTENT_FROZEN",
            "POLICY_DENIED",
        ):
            return 3
        if self.code in ("NETWORK_ERROR", "RATE_LIMIT", "DEADLINE", "BUSY"):
            return 4
        if self.code in ("INTEGRITY_ERROR", "PARTIAL_FAILURE"):
            return 5
        return 6


_URL = re.compile(r"\bhttps?://[^\s\"'<>)\]]+", re.IGNORECASE)
_SUMMARY_LIMIT = 200


def _host_only(match: "re.Match[str]") -> str:
    scheme, _, rest = match.group(0).partition("://")
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    host = authority.rpartition("@")[2]
    return f"{scheme}://{host}/…" if host else f"{scheme}://…"


def error_summary(exc: BaseException, *, limit: int = _SUMMARY_LIMIT) -> str:
    """Summarize an exception for durable state.

    The summary is the type, the `GofileError` code, and URL-scrubbed text bounded to `limit`
    characters. URLs are reduced to scheme and host, so capability links, presigned query strings,
    and URL credentials never reach a stored `last_error`. The exception object is the only place
    that holds the full detail.
    """
    code = f" [{exc.code}]" if isinstance(exc, GofileError) else ""
    text = _URL.sub(_host_only, str(exc)).strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return f"{type(exc).__name__}{code}: {text}" if text else f"{type(exc).__name__}{code}"
