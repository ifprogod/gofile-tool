"""Argument definitions for key derivation, recipients, and signatures."""

import argparse


def _add_crypto_options(transfer: argparse._ActionsContainer) -> None:
    """Key derivation, recipient, signing, and verification key options."""
    transfer.add_argument(
        "--kdf",
        choices=("pbkdf2", "argon2id"),
        default="pbkdf2",
        help="encrypt/archive-upload: AEAD passphrase KDF (pbkdf2 or argon2id)",
    )
    transfer.add_argument(
        "--recipient-pubkey",
        help="encrypt/archive-upload: X25519 recipient public key (hex) for GFTENC02",
    )
    transfer.add_argument(
        "--identity-key-env",
        help="decrypt/archive-download/serve: env var containing X25519 private key (hex)",
    )
    transfer.add_argument(
        "--encrypt-filenames",
        action="store_true",
        help="encrypt: deterministic HMAC-SIV metadata filename encryption",
    )
    transfer.add_argument(
        "--sign-key-env",
        help="sign/pack-upload/repo: env var containing Ed25519 signing private key (hex)",
    )
    transfer.add_argument(
        "--verify-pubkey",
        help="verify-sig/pack-download/pack-inspect/pack-heal/repo: Ed25519 public key (hex)",
    )
    transfer.add_argument(
        "--key-type",
        choices=("x25519", "ed25519"),
        default="x25519",
        help="keygen: asymmetric keypair algorithm (x25519 or ed25519)",
    )
    transfer.add_argument(
        "--audit",
        action="store_true",
        help="keygen: generate an Ed25519 audit-signing keypair into the config directory (0600)",
    )
    transfer.add_argument(
        "--recipient",
        action="append",
        default=[],
        help="envelope-encrypt: X25519 recipient public key (repeatable, hex)",
    )
    transfer.add_argument(
        "--passphrase-env",
        action="append",
        default=[],
        help="envelope-encrypt: environment variable holding a passphrase (repeatable)",
    )
