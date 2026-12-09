"""Selection, streaming transfers, pacing and durable upload orchestration."""


# GFTENC03 is exposed lazily to keep the base install free of crypto imports.
def encrypt_multi(*args: object, **kwargs: object) -> dict[str, object]:
    """Encrypt a file into a multi-recipient `GFTENC03` envelope."""
    from gofile_tool.transfers.envelope import encrypt_file

    return encrypt_file(*args, **kwargs)  # type: ignore[arg-type]


def decrypt_multi(*args: object, **kwargs: object) -> dict[str, object]:
    """Decrypt a multi-recipient `GFTENC03` envelope."""
    from gofile_tool.transfers.envelope import decrypt_file

    return decrypt_file(*args, **kwargs)  # type: ignore[arg-type]
