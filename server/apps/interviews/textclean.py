"""Control-character clean-up for text that reaches an .ics file or an email (U21 review M2)."""

from __future__ import annotations

import re

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]")


def strip_controls(text: str | None, *, keep_newlines: bool = False) -> str:
    """Drop control characters. A lone CR becomes a line break (or a space); tab becomes a space."""
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    value = _CONTROL.sub("", value)
    return value if keep_newlines else value.replace("\n", " ")
