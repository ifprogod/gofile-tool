"""Pack upload limits: chunk-size bounds and the worker cap."""

MIN_CHUNK_BYTES = 1 * 1024 * 1024
DEFAULT_CHUNK_BYTES = 64 * 1024 * 1024
MAX_PACK_WORKERS = 256
