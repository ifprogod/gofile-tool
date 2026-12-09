"""KDF-versioned multi-recipient encryption envelope (``GFTENC03``).

The payload is encrypted once with a random 256-bit data key.  The data key is
wrapped independently for every passphrase and X25519 recipient, so adding a
recipient never re-encrypts the payload and one compromised recipient does not
reveal another recipient's wrapping key.  GFTENC01/GFTENC02 remain unchanged.
"""

from __future__ import annotations

import contextlib as contextlib
import importlib as importlib
import json as json
import os as os
import secrets as secrets
import struct as struct
import tempfile as tempfile
from pathlib import Path as Path
from typing import Any as Any
from typing import BinaryIO as BinaryIO
from typing import Callable as Callable
from typing import Iterable as Iterable
from typing import Optional as Optional
from typing import cast as cast

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.transfers.crypto import MAGIC_V2 as MAGIC_V2
from gofile_tool.transfers.crypto import _derive_argon2id_key as _derive_argon2id_key
from gofile_tool.transfers.crypto import _derive_key as _derive_key
from gofile_tool.transfers.crypto import _x25519_decapsulate as _x25519_decapsulate

from .common import ENVELOPE_VERSION as ENVELOPE_VERSION
from .common import FRAME_BYTES as FRAME_BYTES
from .files import _publish_output as _publish_output
from .files import _run_file_transform as _run_file_transform
from .files import _temporary_output as _temporary_output
from .files import decrypt_file as decrypt_file
from .files import encrypt_file as encrypt_file
from .files import inspect_envelope as inspect_envelope
from .keys import _WRAP_AAD as _WRAP_AAD
from .keys import _aesgcm as _aesgcm
from .keys import _header_bytes as _header_bytes
from .keys import _nonce as _nonce
from .keys import _passphrase_kek as _passphrase_kek
from .keys import _unwrap as _unwrap
from .keys import _wrap as _wrap
from .keys import _x25519_public_bytes as _x25519_public_bytes
from .keys import _x25519_sender_kek as _x25519_sender_kek
from .keys import build_header as build_header
from .stream import _FINAL_FLAG as _FINAL_FLAG
from .stream import MAGIC_V3 as MAGIC_V3
from .stream import MAX_HEADER_BYTES as MAX_HEADER_BYTES
from .stream import _entry_bytes as _entry_bytes
from .stream import _read_exact as _read_exact
from .stream import _unwrap_data_key as _unwrap_data_key
from .stream import decrypt_stream as decrypt_stream
from .stream import encrypt_stream as encrypt_stream
from .stream import read_header as read_header
