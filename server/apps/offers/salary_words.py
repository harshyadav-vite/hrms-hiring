"""The salary-word check on offer letters (plan "No salary in the letter", decision I04).

An offer letter never states pay: it is discussed and agreed outside the letter. So a template is
refused when its text contains pay wording, and the *filled* letter is checked again before it
goes out (a designation or a name could carry the words in).

The list is the plan's (salary, CTC, compensation, remuneration, stipend, LPA, per annum, the
rupee sign, ``Rs.`` or ``INR`` next to a number) plus I04 (allowance, gross, basic pay, take-home,
lakh). Matching is case-insensitive and word-bounded, on text folded so that invisible and format
characters (zero-width, bidi controls, the tag block), accents, full-width forms and Cyrillic or
Greek look-alike letters do not hide a word, and read a second time with letter-spacing and
in-word hyphens removed (``S A L A R Y``, ``sal-ary``).

Beyond the list, and logged as AS-147: plurals of those words, ``lac``/``lacs``, ``rupee(s)``,
dotted ``C.T.C.`` / ``L.P.A.``, a number followed by ``Rs``/``INR`` (``50,000 INR``) and the
``50,000/-`` money notation.
"""

from __future__ import annotations

import re
import unicodedata

MAX_LINE_CHARS = 300

# Look-alike letters (Cyrillic, Greek and a few others) mapped to the Latin letter they imitate.
_CONFUSABLES = {
    ord(a): b
    for a, b in zip(
        "аеорсухіјѕһкмтвнԁԍɑοανρκτιυχΑΒΕΖΗΙΚΜΝΟΡΤΥΧАВЕКМНОРСТУХІЈЅ",
        "aeopcyxijshkmtbhdgaoavpktiuxABEZHIKMNOPTYXABEKMHOPCTYXIJS",
        strict=True,
    )
}
# Latin small capitals (U+1D00 block and friends) carry no decomposition, so NFKD leaves them.
_SMALL_CAPITALS = {
    0x1D00: "a",
    0x0299: "b",
    0x1D04: "c",
    0x1D05: "d",
    0x1D07: "e",
    0xA730: "f",
    0x0262: "g",
    0x029C: "h",
    0x026A: "i",
    0x1D0A: "j",
    0x1D0B: "k",
    0x029F: "l",
    0x1D0D: "m",
    0x0274: "n",
    0x1D0F: "o",
    0x1D18: "p",
    0x0280: "r",
    0xA731: "s",
    0x1D1B: "t",
    0x1D1C: "u",
    0x1D20: "v",
    0x1D21: "w",
    0x028F: "y",
    0x1D22: "z",
}
_CONFUSABLES.update(_SMALL_CAPITALS)
_KEEP_SPACE = {"\t", "\n", "\r", "\x0b", "\x0c"}


def _strip_marks(text: str) -> str:
    """Drop format characters (zero-width, bidi controls, the tag block, soft hyphen), combining
    marks and control characters; spaces of any kind become one plain space."""
    out: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        if category in ("Cf", "Mn", "Me") or (category == "Cc" and ch not in _KEEP_SPACE):
            continue
        out.append(" " if category in ("Zs", "Zl", "Zp") or ch in _KEEP_SPACE else ch)
    return "".join(out)


def normalise(text: str) -> str:
    """The text as it is shown back to the user: compatibility forms folded (NFKC), invisible and
    format characters removed, spaces collapsed."""
    return re.sub(r"\s+", " ", _strip_marks(unicodedata.normalize("NFKC", text))).strip()


def fold(text: str) -> str:
    """The text as it is *matched*: decomposed (NFKD) so accents and compatibility forms fall away,
    marks removed, look-alike letters mapped to Latin, spaces collapsed."""
    folded = _strip_marks(unicodedata.normalize("NFKD", text)).translate(_CONFUSABLES)
    return re.sub(r"\s+", " ", folded).strip()


# Letter-spacing and hyphenation: "S A L A R Y", "sal-ary", "sal- ary", "s.a.l.a.r.y".
_SPACED_LETTERS = re.compile(r"(?<![A-Za-z])(?:[A-Za-z] ){2,}[A-Za-z](?![A-Za-z])")
_INNER_BREAK = re.compile(r"(?<=[A-Za-z])(?:[-._*~·•]|-\s)(?=[A-Za-z])")


def collapse(folded: str) -> str:
    """``folded`` with letter-spacing and in-word hyphens or dots removed, to catch disguises such
    as ``S A L A R Y`` and ``sal-ary``. Only used as a second reading of the same text."""
    joined = _SPACED_LETTERS.sub(lambda m: m.group(0).replace(" ", ""), folded)
    return _INNER_BREAK.sub("", joined)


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


def salary_terms(text: str) -> list[str]:
    """The salary wording found in ``text`` (de-duplicated, in order). The text is read folded
    (accents, look-alike letters, invisible characters) and again with letter-spacing and in-word
    hyphens removed; a term found in either reading counts."""
    folded = fold(text)
    found: list[tuple[int, str]] = []
    for reading in dict.fromkeys((folded, collapse(folded))):
        for pattern in _PATTERNS:
            found.extend((m.start(), m.group(0).strip()) for m in pattern.finditer(reading))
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
