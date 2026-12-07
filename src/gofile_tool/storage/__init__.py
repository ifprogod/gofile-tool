"""Built-in storage plugins and the stable third-party plugin contract."""

from gofile_tool.plugins.sdk import PluginManifest, PluginRegistry, default_registry
from gofile_tool.storage.base import StoragePlugin, clean_key
from gofile_tool.storage.local import LocalStorage

__all__ = [
    "LocalStorage",
    "PluginManifest",
    "PluginRegistry",
    "StoragePlugin",
    "clean_key",
    "default_registry",
]
