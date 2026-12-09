"""Apply exclusive proxy, bounded retry, and structured-failure policies to HTTP requests."""

from gofile_tool.authentication.provider import AUTH_MODES as AUTH_MODES
from gofile_tool.authentication.provider import LANG as LANG
from gofile_tool.authentication.provider import UA as UA
from gofile_tool.authentication.provider import BrowserTokenProvider as BrowserTokenProvider
from gofile_tool.authentication.provider import build_token_provider as build_token_provider
from gofile_tool.authentication.token_pool import TokenPool as TokenPool
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS as UPLOAD_REGIONS

from .client import Transport as Transport
from .config import build_provider as build_provider
from .config import resolve_token as resolve_token
from .config import validate_transport_options as validate_transport_options
from .config import validated_proxy as validated_proxy
from .response import _REAL_REQUESTS_SESSION as _REAL_REQUESTS_SESSION
from .response import _SAFE_API_STATUSES as _SAFE_API_STATUSES
from .response import _CancelSignal as _CancelSignal
from .response import _SessionLease as _SessionLease
from .response import _TokenProvider as _TokenProvider
from .response import decode_response as decode_response
from .response import network_failure_message as network_failure_message

# Base URL of the Gofile API. `client.request` reads it from this module on every call, so
# overriding `gofile_tool.api.transport.API` (tests, loopback simulators) still takes effect.
API = "https://api.gofile.io"
