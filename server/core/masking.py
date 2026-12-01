"""Masked forms of personal data (CONTRACTS section 4.11). Masking happens in selectors."""

from __future__ import annotations

import phonenumbers


def mask_email(e: str) -> str:
    """``ravi.kumar@gmail.com`` -> ``ra****@gmail.com``."""
    local, sep, domain = (e or "").strip().rpartition("@")
    if not sep:
        return "****"
    return f"{local[:2]}****@{domain}"


def mask_phone(p: str) -> str:
    """``+919876543210`` -> ``+91 ••••• 43210`` (country code and the last five digits)."""
    value = (p or "").strip()
    try:
        parsed = phonenumbers.parse(value, None if value.startswith("+") else "IN")
        code = f"+{parsed.country_code}"
        digits = str(parsed.national_number)
    except phonenumbers.NumberParseException:
        code = ""
        digits = "".join(ch for ch in value if ch.isdigit())
    return f"{code} ••••• {digits[-5:]}".strip()


def mask_name(n: str) -> str:
    """First letter of each word, then asterisks. Not used by default (staff see names)."""
    return " ".join((w[:1] + "*" * max(len(w) - 1, 1)) for w in (n or "").split())
