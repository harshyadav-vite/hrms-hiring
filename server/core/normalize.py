"""Normalisation of identifiers before hashing or comparing (CONTRACTS section 4.11, K02, D05)."""

from __future__ import annotations

import unicodedata

import phonenumbers

from core.crypto import keyed_hash
from core.errors import ValidationFailed

GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def _ascii_domain(domain: str) -> str:
    """The domain as IDNA ASCII (``bücher.de`` -> ``xn--bcher-kva.de``). A plain ASCII domain is
    returned untouched, so every hash made before this existed stays valid. A domain that cannot be
    encoded (empty label, label over 63 characters, forbidden characters) is refused."""
    if domain.isascii():
        return domain
    try:
        return domain.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValidationFailed(
            "Enter a valid email address.", field_errors={"email": ["Enter a valid email address."]}
        ) from None


def normalize_email(raw: str) -> str:
    """NFKC, trim, lower-case, IDNA-encode the domain, drop ``+tag`` for every provider, drop
    dots in the local part for Gmail (``googlemail.com`` becomes ``gmail.com``).

    Two spellings of one mailbox (full-width letters, ``a@bücher.de`` / ``a@xn--bcher-kva.de``) get
    one hash. Pure ASCII input comes out exactly as before."""
    value = unicodedata.normalize("NFKC", (raw or "").strip()).lower()
    local, sep, domain = value.rpartition("@")
    if not sep or not local or not domain:
        return value
    domain = _ascii_domain(domain)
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
