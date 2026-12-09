"""Expose the public client, structured errors, and version; perform no network or process I/O on import."""

from typing import TYPE_CHECKING

from gofile_tool.errors import GofileError

__version__ = "0.3.5"
__all__ = ["AsyncGofile", "Gofile", "GofileError", "TokenPool", "__version__"]

if TYPE_CHECKING:
    from gofile_tool.async_client import AsyncGofile as AsyncGofile
    from gofile_tool.authentication.token_pool import TokenPool as TokenPool
    from gofile_tool.client import Gofile as Gofile


def __getattr__(name: str) -> object:
    if name == "Gofile":
        from gofile_tool.client import Gofile as _Gofile

        globals()["Gofile"] = _Gofile
        return _Gofile
    if name == "AsyncGofile":
        from gofile_tool.async_client import AsyncGofile as _AsyncGofile

        globals()["AsyncGofile"] = _AsyncGofile
        return _AsyncGofile
    if name == "TokenPool":
        from gofile_tool.authentication.token_pool import TokenPool as _TokenPool

        globals()["TokenPool"] = _TokenPool
        return _TokenPool
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
