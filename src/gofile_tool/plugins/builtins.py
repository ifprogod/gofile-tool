"""Built-in plugin manifests published under the `gofile_tool.plugins` entry-point group.

`pyproject.toml` maps each entry-point name to one module-level manifest here, so
`PluginRegistry.discover()` and hard-coded registration share the same objects.
"""

from __future__ import annotations

from gofile_tool.plugins.sdk import PLUGIN_API_VERSION, PluginManifest
from gofile_tool.storage import LocalStorage
from gofile_tool.storage.s3 import S3Storage
from gofile_tool.storage.sftp import SFTPStorage
from gofile_tool.storage.webdav import WebDAVStorage

LOCAL = PluginManifest(
    name="local",
    version="1.0.0",
    api_version=PLUGIN_API_VERSION,
    kind="storage",
    factory=LocalStorage,
)
S3 = PluginManifest(
    name="s3",
    version="1.0.0",
    api_version=PLUGIN_API_VERSION,
    kind="storage",
    factory=S3Storage,
)
SFTP = PluginManifest(
    name="sftp",
    version="1.0.0",
    api_version=PLUGIN_API_VERSION,
    kind="storage",
    factory=SFTPStorage,
)
WEBDAV = PluginManifest(
    name="webdav",
    version="1.0.0",
    api_version=PLUGIN_API_VERSION,
    kind="storage",
    factory=WebDAVStorage,
)

BUILTIN_MANIFESTS = (LOCAL, S3, SFTP, WEBDAV)
