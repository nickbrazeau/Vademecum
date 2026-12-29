"""The same authenticated, encrypted backup envelope on the Mac and on managed Linux."""

from __future__ import annotations

import secrets

SEAL = b"VDMH1"


def seal(key: bytes, name: str, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    return SEAL + nonce + AESGCM(key).encrypt(nonce, data, name.encode())


def unseal(key: bytes, name: str, sealed: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    start = len(SEAL)
    try:
        if not sealed.startswith(SEAL):
            raise InvalidTag
        return AESGCM(key).decrypt(sealed[start:start + 12], sealed[start + 12:], name.encode())
    except (InvalidTag, ValueError):
        raise ValueError("That copy was changed, renamed, or sealed with another key.") from None
