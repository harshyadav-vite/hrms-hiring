"""Phone normalisation to E.164 (D05: any country, +91 default).

The browser runs the same rules (`client/src/form-engine/engine/phone.ts`) with the calling-code
list in `shared/form-engine-vectors/calling-codes.json`, which a test keeps equal to the keys of
`phonenumbers.COUNTRY_CODE_TO_REGION_CODE`. On top of the shared rules the server also asks
`phonenumbers.is_possible_number` for every non-Indian number; the browser cannot, so it may take
a few numbers the server then refuses.
"""

from __future__ import annotations

import re

import phonenumbers

from .values import DIGITS, strip_text

CALLING_CODES: frozenset[str] = frozenset(str(c) for c in phonenumbers.COUNTRY_CODE_TO_REGION_CODE)
_INDIA_NATIONAL = re.compile(r"[6-9][0-9]{9}")


def normalize_phone(raw: str) -> str | None:
    """E.164 text for a usable phone number, or None."""
    s = strip_text(raw)
    for ch in " -().\t":
        s = s.replace(ch, "")
    if s == "":
        return None
    if s.startswith("+"):
        digits, international = s[1:], True
    elif s.startswith("00") and len(s) > 2:
        digits, international = s[2:], True
    else:
        digits, international = s, False
    if digits == "" or any(c not in DIGITS for c in digits):
        return None
    if not international:
        if len(digits) == 10:
            code, national = "91", digits
        elif len(digits) == 11 and digits[0] == "0":
            code, national = "91", digits[1:]
        elif len(digits) == 12 and digits.startswith("91"):
            code, national = "91", digits[2:]
        else:
            return None
    else:
        code = ""
        national = ""
        for n in (1, 2, 3):
            if digits[:n] in CALLING_CODES:
                code, national = digits[:n], digits[n:]
                break
        if code == "":
            return None
    if code == "91":
        if not _INDIA_NATIONAL.fullmatch(national):
            return None
    else:
        if code == "1" and len(national) != 10:
            return None
        if len(national) < 4 or len(national) > 12 or len(code) + len(national) > 15:
            return None
        try:
            parsed = phonenumbers.parse("+" + code + national, None)
        except phonenumbers.NumberParseException:
            return None
        if not phonenumbers.is_possible_number(parsed):
            return None
    return "+" + code + national
