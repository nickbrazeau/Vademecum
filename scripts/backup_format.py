"""The same authenticated, encrypted backup envelope on the Mac and on managed Linux."""

from __future__ import annotations

import hashlib
import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO

SEAL = b"VDMH1"
BLOCK = 1024 * 1024
MAX_ARCHIVE = (1 << 36) - 32  # NIST SP 800-38D §5.2.1.1, in bytes, for this single-message format.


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


def seal_stream(key: bytes, name: str, archive: BinaryIO, output: BinaryIO) -> bytes:
    """Write the existing VDMH1 envelope with bounded memory. Return the archive digest for readback."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    if archive.seek(0, os.SEEK_END) > MAX_ARCHIVE:
        raise ValueError("The archive exceeds the limit for a single sealed copy.")
    archive.seek(0)
    nonce = secrets.token_bytes(12)
    writer = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    writer.authenticate_additional_data(name.encode())
    digest = hashlib.sha256()
    output.write(SEAL + nonce)
    while block := archive.read(BLOCK):
        digest.update(block)
        output.write(writer.update(block))
    output.write(writer.finalize())
    output.write(writer.tag)
    return digest.digest()


def check_stream(key: bytes, name: str, sealed: BinaryIO) -> bytes:
    """Authenticate a delivery and return its archive digest without retaining a plaintext copy."""
    return _read_stream(key, name, sealed, None)


@contextmanager
def verified_archive(key: bytes, name: str, sealed: BinaryIO, *, directory: Path) -> Iterator[BinaryIO]:
    """Do not give the caller a reader until the entire archive has authenticated."""
    with TemporaryFile(dir=directory) as scratch:
        _read_stream(key, name, sealed, scratch)
        scratch.seek(0)
        yield scratch


def _read_stream(key: bytes, name: str, sealed: BinaryIO, scratch: BinaryIO | None) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    try:
        size = sealed.seek(0, os.SEEK_END) - len(SEAL) - 12 - 16
        if not 0 <= size <= MAX_ARCHIVE:
            raise InvalidTag
        sealed.seek(-16, os.SEEK_END)
        tag = sealed.read(16)
        sealed.seek(0)
        if sealed.read(len(SEAL)) != SEAL:
            raise InvalidTag
        reader = Cipher(algorithms.AES(key), modes.GCM(sealed.read(12), tag)).decryptor()
        reader.authenticate_additional_data(name.encode())
        digest = hashlib.sha256()
        while size:
            block = sealed.read(min(size, BLOCK))
            if not block:
                raise InvalidTag
            size -= len(block)
            data = reader.update(block)
            digest.update(data)
            if scratch is not None:
                scratch.write(data)
        final = reader.finalize()
        digest.update(final)
        if scratch is not None:
            scratch.write(final)
        return digest.digest()
    except (InvalidTag, ValueError):
        raise ValueError("That copy was changed, renamed, or sealed with another key.") from None
