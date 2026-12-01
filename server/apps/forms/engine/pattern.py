"""Author-supplied regular expressions: one dialect that Python `re` and JavaScript RegExp
(`u` flag) read the same, and that cannot run away.

A pattern is accepted only if this scanner can rewrite it into a normalised form: `.` becomes
`[^\\n]`, `\\s` becomes an explicit ASCII set, escapes are limited to a whitelist, and the
pattern is refused when it
- is longer than 200 characters,
- puts any quantifier (`* + ? {n,m}`) on a group, a lookahead or an assertion (this removes nested
  quantifiers and quantified alternation, the sources of catastrophic backtracking),
- has more than 2 flexible quantifiers (`*`, `+`, `?`, `{n,}`, `{n,m}` with m above n; fixed
  `{n}` is free),
- uses named or inline-flag groups, lookbehind, possessive quantifiers, back references, `{,n}`,
  literal braces or a nested class,
- does not compile.
A pattern is only run on answers of at most 500 characters. TypeScript twin: `engine/pattern.ts`.
"""

from __future__ import annotations

import re
from functools import lru_cache

PATTERN_MAX = 200
FLEXIBLE_MAX = 2
INPUT_MAX = 500
_REPEAT_MAX = 1000

_SYNTAX = "^$\\.*+?()[]{}|/"
_CLASS_SYNTAX = "^$\\.*+?()[]{}|/-"
_QUANT = re.compile(r"\{([0-9]+)(?:(,)([0-9]*))?\}", re.ASCII)
_SPACE_SET = r" \t\n\r\f\v"


def _class(p: str, i: int) -> tuple[str, int] | None:
    """Rewrite the character class starting at p[i] == '['; returns (text, index after it)."""
    n = len(p)
    j = i + 1
    neg = False
    if j < n and p[j] == "^":
        neg = True
        j += 1
    tokens: list[tuple[str, str]] = []  # (kind, text); kind: "set", "chr", "dash"
    first = True
    while True:
        if j >= n:
            return None
        ch = p[j]
        if ch == "]":
            if first:
                return None
            break
        if ch == "\\":
            e = p[j + 1] if j + 1 < n else ""
            if e in ("d", "D", "w", "W"):
                tokens.append(("set", "\\" + e))
            elif e == "s":
                tokens.append(("set", _SPACE_SET))
            elif e in ("n", "r", "t", "f", "v"):
                tokens.append(("chr", "\\" + e))
            elif e != "" and e in _CLASS_SYNTAX:
                tokens.append(("chr", "\\" + e))
            else:
                return None
            j += 2
        else:
            if ch == "[":
                return None
            if ch in "&|~-" and j + 1 < n and p[j + 1] == ch:
                return None
            tokens.append(("dash" if ch == "-" else "chr", ch))
            j += 1
        first = False
    for k, (kind, _text) in enumerate(tokens):
        if kind != "dash" or k == 0 or k == len(tokens) - 1:
            continue
        if tokens[k - 1][0] == "set" or tokens[k + 1][0] == "set":
            return None
    return "[" + ("^" if neg else "") + "".join(t for _k, t in tokens) + "]", j + 1


def _translate(p: str) -> str | None:
    if len(p) > PATTERN_MAX:
        return None
    out: list[str] = []
    n = len(p)
    i = 0
    flexible = 0
    depth = 0
    atom = "none"  # none | char | group | assert | quant
    while i < n:
        c = p[i]
        if c == "\\":
            e = p[i + 1] if i + 1 < n else ""
            if e == "s":
                out.append("[" + _SPACE_SET + "]")
            elif e == "S":
                out.append("[^" + _SPACE_SET + "]")
            elif e in ("d", "D", "w", "W", "n", "r", "t", "f", "v", "b", "B") and e != "":
                out.append("\\" + e)
            elif e != "" and e in _SYNTAX:
                out.append("\\" + e)
            else:
                return None
            atom = "assert" if e in ("b", "B") else "char"
            i += 2
        elif c == "[":
            res = _class(p, i)
            if res is None:
                return None
            out.append(res[0])
            i = res[1]
            atom = "char"
        elif c == "(":
            if p.startswith("(?", i):
                if p[i + 2 : i + 3] not in (":", "=", "!") or i + 2 >= n:
                    return None
                out.append(p[i : i + 3])
                i += 3
            else:
                out.append("(")
                i += 1
            depth += 1
            atom = "none"
        elif c == ")":
            if depth == 0:
                return None
            depth -= 1
            out.append(")")
            i += 1
            atom = "group"
        elif c in "*+?":
            if atom != "char":
                return None
            flexible += 1
            out.append(c)
            i += 1
            if i < n and p[i] == "?":
                out.append("?")
                i += 1
            elif i < n and p[i] == "+":
                return None
            atom = "quant"
        elif c == "{":
            m = _QUANT.match(p, i)
            if m is None or atom != "char":
                return None
            lo = int(m.group(1))
            if m.group(2) is None:
                hi = lo
            elif m.group(3) == "":
                hi = None
            else:
                hi = int(m.group(3))
            if lo > _REPEAT_MAX or (hi is not None and (hi > _REPEAT_MAX or hi < lo)):
                return None
            if hi is None or hi > lo:
                flexible += 1
            out.append(m.group(0))
            i = m.end()
            if i < n and p[i] == "?":
                out.append("?")
                i += 1
            elif i < n and p[i] == "+":
                return None
            atom = "quant"
        elif c in "}]":
            return None
        elif c == ".":
            out.append("[^\\n]")
            i += 1
            atom = "char"
        elif c in "^$":
            out.append(c)
            i += 1
            atom = "assert"
        elif c == "|":
            out.append("|")
            i += 1
            atom = "none"
        else:
            out.append(c)
            i += 1
            atom = "char"
    if depth != 0 or flexible > FLEXIBLE_MAX:
        return None
    return "".join(out)


@lru_cache(maxsize=512)
def compile_pattern(p: str) -> re.Pattern[str] | None:
    translated = _translate(p)
    if translated is None:
        return None
    try:
        return re.compile(translated, re.ASCII)
    except re.error:
        return None


def pattern_problem(p: str) -> bool:
    """True when the pattern is outside the shared, safe dialect."""
    return compile_pattern(p) is None


def pattern_search(p: str, s: str) -> bool:
    """Unanchored search. Answers longer than 500 characters never match (and are never scanned)."""
    compiled = compile_pattern(p)
    if compiled is None or len(s) > INPUT_MAX:
        return False
    return compiled.search(s) is not None
