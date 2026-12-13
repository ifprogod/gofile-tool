"""Authenticated streaming and O(1) random-access encryption (`GFTENC01` and `GFTENC02`).

- `GFTENC01`: PBKDF2-HMAC-SHA256 + AES-256-GCM 1 MiB framed stream.
- `GFTENC02`: Argon2id memory-hard KDF, X25519 public-key encryption via HKDF-SHA256, and PBKDF2.
- `decrypt_range`: O(1) random-access plaintext range decryption over local files or HTTP Range.
- `read_header`: one header parse and key derivation, reusable by every `decrypt_range` call.
- `encrypt_filename` / `decrypt_filename`: deterministic AES-256-GCM-SIV filenames.
"""

from gofile_tool.errors import GofileError as GofileError
from gofile_tool.filesystem.source import open_source as open_source
from gofile_tool.filesystem.store import SafeStore as SafeStore

from .common import ENCRYPTED_SUFFIX as ENCRYPTED_SUFFIX
from .common import FRAME_PLAIN_BYTES as FRAME_PLAIN_BYTES
from .common import GCM_TAG_LEN as GCM_TAG_LEN
from .common import HEADER_V2_LEN as HEADER_V2_LEN
from .common import MAGIC as MAGIC
from .common import MAGIC_V2 as MAGIC_V2
from .common import NONCE_LEN as NONCE_LEN
from .common import SALT_LEN as SALT_LEN
from .common import X25519_KEY_LEN as X25519_KEY_LEN
from .files import FILENAME_PREFIX as FILENAME_PREFIX
from .files import decrypt_file as decrypt_file
from .files import decrypt_filename as decrypt_filename
from .files import encrypt_file as encrypt_file
from .files import encrypt_filename as encrypt_filename
from .keys import _crypto_aead as _crypto_aead
from .keys import _decode_x25519_hex as _decode_x25519_hex
from .keys import _derive_argon2id_key as _derive_argon2id_key
from .keys import _derive_key as _derive_key
from .keys import _require_aesgcm as _require_aesgcm
from .keys import _x25519_decapsulate as _x25519_decapsulate
from .keys import _x25519_encapsulate as _x25519_encapsulate
from .keys import generate_x25519_keypair as generate_x25519_keypair
from .ranges import FULL_WIRE_FRAME as FULL_WIRE_FRAME
from .ranges import decrypt_range as decrypt_range
from .ranges import encrypted_geometry as encrypted_geometry
from .ranges import read_header as read_header
from .stream import HEADER_V1_LEN as HEADER_V1_LEN
from .stream import MODE_ARGON2ID as MODE_ARGON2ID
from .stream import MODE_PBKDF2 as MODE_PBKDF2
from .stream import MODE_X25519 as MODE_X25519
from .stream import _aad as _aad
from .stream import _chunk_nonce as _chunk_nonce
from .stream import _parse_header_bytes as _parse_header_bytes
from .stream import decrypt_stream as decrypt_stream
from .stream import encrypt_stream as encrypt_stream
