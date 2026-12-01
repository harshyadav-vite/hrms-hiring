"""Small, exact value helpers shared by every part of the engine.

The TypeScript engine (`client/src/form-engine/engine/values.ts`) implements the same functions
line for line. Anything here that depends on a Python-only behaviour (Unicode whitespace, str.lower,
`\\d` matching other scripts, len() of surrogate pairs) is spelled out so both sides agree on the
shared vectors in `shared/form-engine-vectors/`.
"""

from __future__ import annotations

import math
import re
from typing import Any

# Fixed whitespace set (str.strip() and JS trim() differ on the rest of Unicode).
WS = " \t\n\r\x0b\x0c   ﻿"
DIGITS = "0123456789"

_MAX_DIGITS_TEXT = re.compile(r"-?[0-9]{1,15}(?:\.[0-9]{1,15})?")
_ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")

# Regex sources shared with the TypeScript side (anchored there with ^(?:...)$). Always ASCII.
EMAIL_SOURCE = r"[^ \t\r\n\f\v@]+@[^ \t\r\n\f\v@]+\.[^ \t\r\n\f\v@]+"
URL_SOURCE = r"https?://(?:[a-z0-9-]+\.)+[a-z0-9-]+(?::[0-9]{1,5})?(?:[/?#][^ \t\r\n\f\v]*)?"
NUMBER_TEXT_SOURCE = r"-?[0-9]+(?:\.[0-9]+)?"

_EMAIL = re.compile(EMAIL_SOURCE, re.ASCII)
_URL = re.compile(URL_SOURCE, re.ASCII | re.IGNORECASE)
_NUMBER_TEXT = re.compile(NUMBER_TEXT_SOURCE, re.ASCII)


def strip_text(s: str) -> str:
    return s.strip(WS)


def norm_text(s: str) -> str:
    """Line breaks become LF, then the fixed whitespace set is trimmed from both ends."""
    return strip_text(s.replace("\r\n", "\n").replace("\r", "\n"))


def ascii_lower(s: str) -> str:
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def text_len(s: str) -> int:
    """Length in code points (JS counts UTF-16 units; the TS side uses Array.from)."""
    return len(s)


def is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def is_int(v: Any) -> bool:
    return is_number(v) and float(v).is_integer()


def to_int(v: float | int) -> int | float:
    return int(v) if float(v).is_integer() else v


def coerce_number(v: Any) -> int | float | None:
    """A finite number, or numeric text such as "5" / "-2.50" (at most 15+15 digits); else None."""
    if is_number(v):
        return to_int(v)
    if isinstance(v, str):
        t = strip_text(v)
        if _MAX_DIGITS_TEXT.fullmatch(t):
            return to_int(float(t)) if "." in t else int(t)
    return None


def decimals_of(x: int | float) -> int:
    """Number of decimal places of the shortest representation (exponent form handled)."""
    if is_int(x):
        return 0
    mantissa, _, exp = repr(float(x)).partition("e")
    frac = mantissa.split(".")[1] if "." in mantissa else ""
    places = len(frac.rstrip("0")) - (int(exp) if exp else 0)
    return max(0, places)


def is_iso_date(s: Any) -> bool:
    if not isinstance(s, str):
        return False
    m = _ISO_DATE.fullmatch(s)
    if not m:
        return False
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 1 or mo < 1 or mo > 12 or d < 1:
        return False
    leap = y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1]
    return d <= days


def is_email(s: str) -> bool:
    return len(s) <= 254 and _EMAIL.fullmatch(s) is not None


def is_url(s: str) -> bool:
    return _URL.fullmatch(s) is not None


def is_number_text(s: str) -> bool:
    return _NUMBER_TEXT.fullmatch(s) is not None


def url_host(s: str) -> str:
    rest = s[s.index("://") + 3 :]
    for i, ch in enumerate(rest):
        if ch in ":/?#":
            rest = rest[:i]
            break
    return ascii_lower(rest)


def host_matches(host: str, hint: str) -> bool:
    h = ascii_lower(strip_text(hint))
    if h.startswith("www."):
        h = h[4:]
    return host == h or host.endswith("." + h)


# ---- author-supplied regular expressions -----------------------------------------------------

PATTERN_MAX = 200
_PATTERN_GROUP = re.compile(r"(?<!\\)\((?!\?[:=!])\?")  # (?P<..>, (?i), (?<=..), (?>..)
_PATTERN_NESTED = re.compile(r"(?<!\\)\([^()]*[+*][^()]*\)[+*{]")
_PATTERN_POSSESSIVE = re.compile(r"(?<!\\)[*+?}]\+")
_PATTERN_ESCAPE = re.compile(r"\\[AZzGpPkK]")


def pattern_problem(p: str) -> bool:
    """True when the pattern is outside the subset both engines accept."""
    if len(p) > PATTERN_MAX:
        return True
    if (
        _PATTERN_GROUP.search(p)
        or _PATTERN_NESTED.search(p)
        or _PATTERN_POSSESSIVE.search(p)
        or _PATTERN_ESCAPE.search(p)
    ):
        return True
    try:
        re.compile(p, re.ASCII)
    except re.error:
        return True
    return False


def pattern_search(p: str, s: str) -> bool:
    try:
        return re.search(p, s, re.ASCII) is not None
    except re.error:
        return False
