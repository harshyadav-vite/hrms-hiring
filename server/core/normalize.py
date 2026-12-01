"""Normalisation of identifiers before hashing or comparing (CONTRACTS section 4.11, K02, D05)."""

from __future__ import annotations

import phonenumbers

from core.crypto import keyed_hash
from core.errors import ValidationFailed

GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def normalize_email(raw: str) -> str:
    """Trim, lower-case, drop ``+tag`` for every provider, drop dots in the local part for Gmail
    (``googlemail.com`` becomes ``gmail.com``)."""
    value = (raw or "").strip().lower()
    local, sep, domain = value.rpartition("@")
    if not sep or not local or not domain:
        return value
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def normalize_phone(raw: str, default_region: str = "IN") -> str:
    """E.164. A number without a country code is read in ``default_region`` (+91 by default)."""
    try:
        parsed = phonenumbers.parse((raw or "").strip(), default_region)
    except phonenumbers.NumberParseException:
        parsed = None
    if parsed is None or not phonenumbers.is_valid_number(parsed):
        raise ValidationFailed(
            "Enter a valid phone number, with the country code if it is not an Indian number.",
            code="PHONE_INVALID",
            field_errors={"phone": ["Enter a valid phone number."]},
        )
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def email_hash(raw: str) -> str:
    return keyed_hash(normalize_email(raw), purpose="email")


def phone_hash(raw: str) -> str:
    return keyed_hash(normalize_phone(raw), purpose="phone")
