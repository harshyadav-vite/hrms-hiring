"""Encryption at rest and keyed hashes (CONTRACTS section 4.10).

``ENCRYPTION_KEYS`` is a comma-separated list of Fernet keys, newest first: the first key encrypts,
every key can decrypt, so keys rotate without downtime (``rotate_encrypted_columns``).
``HMAC_KEY`` (urlsafe base64, 32 bytes) keys the lookup hashes (email, phone, tokens, OTPs).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

PURPOSES = frozenset({"email", "phone", "token", "otp", "device", "idempotency", "refresh_next"})


def _multi_fernet() -> MultiFernet:
    keys = [k for k in settings.ENCRYPTION_KEYS if k]
    if not keys:
        raise ImproperlyConfigured("ENCRYPTION_KEYS is not set — copy .env.example")
    return MultiFernet([Fernet(k.encode() if isinstance(k, str) else k) for k in keys])


def encrypt(plaintext: str | bytes) -> bytes:
    data = plaintext.encode("utf-8") if isinstance(plaintext, str) else bytes(plaintext)
    return _multi_fernet().encrypt(data)


def decrypt(token: bytes) -> bytes:
    return _multi_fernet().decrypt(bytes(token))


def reencrypt(token: bytes) -> bytes:
    """Re-encrypt an existing token with the newest key (used by key rotation)."""
    return _multi_fernet().rotate(bytes(token))


def encrypt_json(obj: Any) -> bytes:
    return encrypt(json.dumps(obj, separators=(",", ":"), default=str))


def decrypt_json(token: bytes) -> Any:
    return json.loads(decrypt(token).decode("utf-8"))


def _hmac_key() -> bytes:
    """HMAC_KEY is urlsafe base64 of 32+ bytes. No silent fallback: a bad key stops the app."""
    raw = settings.HMAC_KEY
    if not raw:
        raise ImproperlyConfigured("HMAC_KEY is not set — copy .env.example")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except Exception:  # noqa: BLE001
        raise ImproperlyConfigured("HMAC_KEY is not valid urlsafe base64") from None
    if len(key) < 32:
        raise ImproperlyConfigured("HMAC_KEY must decode to at least 32 bytes")
    return key


def keyed_hash(value: str, *, purpose: str) -> str:
    """Hex HMAC-SHA256(HMAC_KEY, purpose + NUL + value). Different purposes never collide."""
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown hash purpose '{purpose}' (known: {sorted(PURPOSES)})")
    message = f"{purpose}\0{value}".encode()
    return hmac.new(_hmac_key(), message, hashlib.sha256).hexdigest()


def token_hash(raw: str) -> str:
    return keyed_hash(raw, purpose="token")


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


# --- model fields ---


class EncryptedTextField(models.BinaryField):
    """``str`` in Python, Fernet bytes in the database. Not searchable: keep a keyed hash too."""

    pii = "sensitive"

    def from_db_value(self, value, expression, connection):
        return None if value is None else decrypt(value).decode("utf-8")

    def to_python(self, value):
        if value is None or isinstance(value, str):
            return value
        return decrypt(value).decode("utf-8")

    def get_prep_value(self, value):
        if value is None:
            return None
        return encrypt(str(value))

    def value_to_string(self, obj):
        return self.value_from_object(obj)


class EncryptedJSONField(models.BinaryField):
    pii = "sensitive"

    def from_db_value(self, value, expression, connection):
        return None if value is None else decrypt_json(value)

    def to_python(self, value):
        if value is None or isinstance(value, (dict, list, int, float, bool)):
            return value
        if isinstance(value, str):
            return value
        return decrypt_json(value)

    def get_prep_value(self, value):
        return None if value is None else encrypt_json(value)

    def value_to_string(self, obj):
        return json.dumps(self.value_from_object(obj), default=str)


__all__ = [
    "EncryptedJSONField",
    "EncryptedTextField",
    "InvalidToken",
    "decrypt",
    "decrypt_json",
    "encrypt",
    "encrypt_json",
    "keyed_hash",
    "new_token",
    "reencrypt",
    "token_hash",
]
