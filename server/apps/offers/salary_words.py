"""The salary-word check on offer letters (plan "No salary in the letter", decision I04).

An offer letter never states pay: it is discussed and agreed outside the letter. So a template is
refused when its text contains pay wording, and the *filled* letter is checked again before it
goes out (a designation or a name could carry the words in).

The list is the plan's (salary, CTC, compensation, remuneration, stipend, LPA, per annum, the
rupee sign, ``Rs.`` or ``INR`` next to a number) plus I04 (allowance, gross, basic pay, take-home,
lakh). Matching is case-insensitive and word-bounded, on text with zero-width characters removed
and compatibility forms folded (NFKC), so ``S\\u200balary`` and full-width letters do not slip by.

Beyond the list, and logged as AS-147: plurals of those words, ``lac``/``lacs``, ``rupee(s)``,
dotted ``C.T.C.`` / ``L.P.A.``, a number followed by ``Rs``/``INR`` (``50,000 INR``) and the
``50,000/-`` money notation.
"""

from __future__ import annotations

import re
import unicodedata

MAX_LINE_CHARS = 300
_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­᠎"), None)

_WORDS = (
    r"salar(?:y|ies)",
    r"c\.?t\.?c",
    r"compensation",
    r"remuneration",
    r"stipends?",
    r"l\.?p\.?a",
    r"per\s+annum",
    r"allowances?",
    r"gross",
    r"basic\s+pay",
    r"take[\s\-]*home",
    r"lakhs?",
    r"lacs?",
    r"rupees?",
)
_WORD_RE = re.compile(r"(?<!\w)(?:" + "|".join(_WORDS) + r")(?!\w)", re.IGNORECASE)
# The rupee sign (and its look-alike sign U+20A8) means money wherever it appears.
_SYMBOL_RE = re.compile("[₹₨]")
# Rs / Rs. / INR directly before a number: "Rs. 5,00,000", "INR50000", "Rs:5000".
_CURRENCY_FIRST = re.compile(r"(?<!\w)(?:rs\.?|inr)\s*[:\-]?\s*\d", re.IGNORECASE)
# A number directly before Rs / INR: "50,000 INR", "5000 Rs".
_CURRENCY_LAST = re.compile(r"\d[\d,.]*\s*(?:rs\b\.?|inr(?!\w))", re.IGNORECASE)
# "50,000/-"
_SLASH_DASH = re.compile(r"\d\s*/-(?!\w)")

_PATTERNS = (_WORD_RE, _SYMBOL_RE, _CURRENCY_FIRST, _CURRENCY_LAST, _SLASH_DASH)


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).translate(_INVISIBLE)).strip()


def salary_terms(text: str) -> list[str]:
    """The salary wording found in ``text`` (as written, de-duplicated, in order)."""
    clean = normalise(text)
    found: list[tuple[int, str]] = []
    for pattern in _PATTERNS:
        found.extend((m.start(), m.group(0).strip()) for m in pattern.finditer(clean))
    seen: set[str] = set()
    out: list[str] = []
    for _pos, term in sorted(found):
        key = term.casefold()
        if key not in seen:
            seen.add(key)
            out.append(term)
    return out


def find_salary_lines(lines: list[str]) -> list[str]:
    """The lines with salary wording (each trimmed to 300 characters, repeated lines once)."""
    out: list[str] = []
    for line in lines:
        if salary_terms(line):
            shown = normalise(line)
            shown = shown if len(shown) <= MAX_LINE_CHARS else shown[: MAX_LINE_CHARS - 1] + "…"
            if shown not in out:
                out.append(shown)
    return out
