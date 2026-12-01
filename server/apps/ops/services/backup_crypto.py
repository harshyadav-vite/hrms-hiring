"""Streaming authenticated encryption for database backups (B03; no gpg on Windows).

File layout (everything big-endian)::

    "HRMSBK1"                      7 bytes   format marker
    salt                           16 bytes  random, for scrypt
    then frames, each:
      final flag                   1 byte    0 or 1 (1 only on the last frame)
      ciphertext length            4 bytes   (includes the 16-byte GCM tag)
      nonce                        12 bytes  random per frame
      ciphertext + tag

* Cipher AES-256-GCM, key = scrypt(passphrase, salt, N=2**15, r=8, p=1).
* Plaintext is cut into 1 MiB frames, so a 2 GB dump never sits in memory.
* The associated data of every frame is ``header + frame index + final flag``: a frame cannot be
  moved, repeated, dropped from the middle, or the file cut short without the tag check failing.
* Frame 0 always holds a known marker text. If it does not decrypt, the passphrase is wrong (or
  the header was altered); a failure in any later frame means the file was damaged or tampered
  with. The two cases get different errors.
"""

from __future__ import annotations

import os
import struct
from collections.abc import Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"HRMSBK1"
SALT_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
CHUNK_SIZE = 1024 * 1024
VERIFIER = b"HRMS-BACKUP-KEY-CHECK"
MIN_PASSPHRASE_LENGTH = 12
_FRAME_HEAD = struct.Struct(">BI")


class BackupError(Exception):
    """Base class: the message is safe to show to an operator (never contains the passphrase)."""


class WrongPassphrase(BackupError):
    pass


class BackupCorrupt(BackupError):
    pass


def derive_key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode("utf-8"))


def check_passphrase(passphrase: str) -> None:
    if len(passphrase or "") < MIN_PASSPHRASE_LENGTH:
        raise BackupError(
            "BACKUP_ENCRYPTION_PASSPHRASE is not set or shorter than "
            f"{MIN_PASSPHRASE_LENGTH} characters."
        )


def _aad(header: bytes, index: int, final: bool) -> bytes:
    return header + index.to_bytes(8, "big") + (b"\x01" if final else b"\x00")


def read_full(src: BinaryIO, size: int) -> bytes:
    """Read exactly ``size`` bytes unless the stream ends first (pipes return short reads)."""
    parts: list[bytes] = []
    remaining = size
    while remaining:
        piece = src.read(remaining)
        if not piece:
            break
        parts.append(piece)
        remaining -= len(piece)
    return b"".join(parts)


def _write_frame(dst: BinaryIO, aes: AESGCM, header: bytes, index: int, data: bytes, final: bool):
    nonce = os.urandom(NONCE_LEN)
    sealed = aes.encrypt(nonce, data, _aad(header, index, final))
    dst.write(_FRAME_HEAD.pack(1 if final else 0, len(sealed)))
    dst.write(nonce)
    dst.write(sealed)


def encrypt_stream(src: BinaryIO, dst: BinaryIO, passphrase: str) -> int:
    """Encrypt ``src`` into ``dst``. Returns the number of plaintext bytes."""
    check_passphrase(passphrase)
    salt = os.urandom(SALT_LEN)
    header = MAGIC + salt
    aes = AESGCM(derive_key(passphrase, salt))
    dst.write(header)
    _write_frame(dst, aes, header, 0, VERIFIER, final=False)
    total = 0
    index = 1
    current = read_full(src, CHUNK_SIZE)
    while True:
        following = read_full(src, CHUNK_SIZE)  # read ahead: we must know which frame is last
        final = not following
        total += len(current)
        _write_frame(dst, aes, header, index, current, final)
        if final:
            return total
        current, index = following, index + 1


def _read_header(src: BinaryIO) -> bytes:
    header = read_full(src, len(MAGIC) + SALT_LEN)
    if len(header) < len(MAGIC) + SALT_LEN or not header.startswith(MAGIC):
        raise BackupCorrupt("This is not an HRMS backup file (wrong header).")
    return header


def _read_frame(src: BinaryIO, header: bytes, index: int, aes: AESGCM) -> tuple[bytes, bool]:
    head = read_full(src, _FRAME_HEAD.size)
    if len(head) < _FRAME_HEAD.size:
        raise BackupCorrupt("The backup file is cut short (it ends before its last block).")
    flag, length = _FRAME_HEAD.unpack(head)
    if flag not in (0, 1) or length < TAG_LEN or length > CHUNK_SIZE + TAG_LEN:
        raise BackupCorrupt(f"The backup file is damaged (bad block header at block {index}).")
    body = read_full(src, NONCE_LEN + length)
    if len(body) < NONCE_LEN + length:
        raise BackupCorrupt("The backup file is cut short (a block is incomplete).")
    nonce, sealed = body[:NONCE_LEN], body[NONCE_LEN:]
    final = bool(flag)
    try:
        return aes.decrypt(nonce, sealed, _aad(header, index, final)), final
    except InvalidTag:
        raise BackupCorrupt(
            "The backup file is damaged or has been tampered with "
            f"(block {index} failed its check)."
        ) from None


def decrypt_stream(src: BinaryIO, passphrase: str) -> Iterator[bytes]:
    """Check the passphrase now, then return a generator of plaintext chunks.

    Raises ``WrongPassphrase`` immediately (before any output) and ``BackupCorrupt`` from the
    generator when a later block fails its check or the file ends early."""
    check_passphrase(passphrase)
    header = _read_header(src)
    aes = AESGCM(derive_key(passphrase, header[len(MAGIC) :]))
    try:
        marker, final = _read_frame(src, header, 0, aes)
    except BackupCorrupt as exc:
        if "block 0 failed" in str(exc):
            raise WrongPassphrase(
                "Cannot decrypt this backup: the passphrase is wrong (or the file header was "
                "changed)."
            ) from None
        raise
    if marker != VERIFIER or final:
        raise BackupCorrupt("The backup file is damaged (key check block is wrong).")
    return _plaintext(src, header, aes)


def _plaintext(src: BinaryIO, header: bytes, aes: AESGCM) -> Iterator[bytes]:
    index = 1
    while True:
        data, final = _read_frame(src, header, index, aes)
        if data:
            yield data
        if final:
            if src.read(1):
                raise BackupCorrupt("The backup file has extra data after its last block.")
            return
        index += 1
