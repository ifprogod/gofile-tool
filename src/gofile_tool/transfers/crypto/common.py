"""Wire-format constants for the framed AEAD container."""

MAGIC = b"GFTENC01"


MAGIC_V2 = b"GFTENC02"


ENCRYPTED_SUFFIX = ".gftenc"


SALT_LEN = 16


NONCE_LEN = 12


X25519_KEY_LEN = 32


GCM_TAG_LEN = 16


FRAME_PLAIN_BYTES = 1 << 20


HEADER_V2_LEN = len(MAGIC_V2) + 1 + SALT_LEN + NONCE_LEN + X25519_KEY_LEN  # 69 bytes
