"""Apply exclusive proxy, bounded retry, and structured-failure policies to HTTP requests."""

import logging as logging
import os as os
import secrets as secrets
import threading as threading
import time as time
from typing import Any as Any
from typing import Callable as Callable
from typing import Iterable as Iterable
from typing import Optional as Optional
from typing import Protocol as Protocol
from typing import cast as cast
from urllib.parse import urlsplit as urlsplit

import requests as requests
from requests.adapters import HTTPAdapter as HTTPAdapter

from gofile_tool.authentication.provider import AUTH_MODES as AUTH_MODES
from gofile_tool.authentication.provider import LANG as LANG
from gofile_tool.authentication.provider import UA as UA
from gofile_tool.authentication.provider import BrowserTokenProvider as BrowserTokenProvider
from gofile_tool.authentication.provider import build_token_provider as build_token_provider
from gofile_tool.authentication.token_pool import TokenPool as TokenPool
from gofile_tool.errors import GofileError as GofileError
from gofile_tool.transfers.upload_regions import UPLOAD_REGIONS as UPLOAD_REGIONS

from .client import API as API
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
