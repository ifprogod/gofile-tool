"""Local zero-root virtual storage gateways (`http`, `webdav`, and `s3`)."""

from gofile_tool.gateways.http_stream import create_http_gateway
from gofile_tool.gateways.s3 import create_s3_gateway
from gofile_tool.gateways.webdav import create_webdav_gateway

__all__ = [
    "create_http_gateway",
    "create_s3_gateway",
    "create_webdav_gateway",
]
