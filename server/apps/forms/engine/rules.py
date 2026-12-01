"""Per-type answer rules: `process(question, raw)` returns (codes, cleaned).

`cleaned` is EMPTY when nothing was answered; otherwise the normalised value (trimmed text, E.164
phone, numbers coerced...). If the raw value cannot be normalised the best effort or the raw
value is returned: validation, not cleaning, is what rejects it. TypeScript twin:
`client/src/form-engine/engine/rules.ts`.
"""

from __future__ import annotations

from typing import Any

from .constants import (
    COMPENSATION_MAX,
    FILE_EXTENSIONS,
    FILE_KINDS,
    FILE_MAX_FILES_DEFAULT,
    FILE_MAX_MB_DEFAULT,
    FILENAME_MAX,
    LINK_MAX,
    LIST_MAX,
    MB,
    OTHER_TEXT_MAX,
    PARAGRAPH_MAX,
    PHONE_INPUT_MAX,
    ROW_TEXT_MAX,
    ROWS_MAX,
    SCALE_DEFAULT,
    SCORE_MAX,
    SHORT_TEXT_MAX,
    TEXT_HARD_MAX,
    YEAR_MAX,
    YEAR_MIN,
)
from .pattern import pattern_search
from .phone import normalize_phone
from .values import (
    ascii_lower,
    coerce_number,
    decimals_of,
    host_matches,
    is_email,
    is_int,
    is_iso_date,
    is_number,
    is_number_text,
    is_token,
    is_url,
    norm_text,
    strip_text,
    text_len,
    to_int,
    url_host,
)


class _Empty:
    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "EMPTY"


EMPTY = _Empty()


def _blank_text(v: Any) -> bool:
    return v is None or (isinstance(v, str) and strip_text(v) == "")


def is_empty(qtype: str, raw: Any) -> bool:
    """Is this raw answer 'not answered' for this question type? (False for false, 0, 'other')."""
    if qtype in ("short_text", "paragraph", "link", "number", "date", "linear_scale", "dropdown"):
        return _blank_text(raw)
    if qtype == "yes_no":
        return raw is None
    if qtype in ("checkboxes", "file", "education", "experience"):
        return raw is None or (isinstance(raw, list) and len(raw) == 0)
    if qtype == "multiple_choice":
        if raw is None:
            return True
        return isinstance(raw, dict) and _blank_text(raw.get("optionId"))
    if qtype == "compensation":
        if raw is None:
            return True
        return isinstance(raw, dict) and _blank_text(raw.get("amount"))
    return raw is None


def _dedupe(codes: list[str]) -> list[str]:
    out: list[str] = []
    for c in codes:
        if c not in out:
            out.append(c)
    return out


# ---- text ----


def _text(
    q: dict[str, Any], v: dict[str, Any], raw: Any, default_max: int | None
) -> tuple[list[str], Any]:
    if not isinstance(raw, str):
        return ["invalid"], raw
    s = norm_text(raw)
    codes: list[str] = []
    n = text_len(s)
    if "minLength" in v and n < v["minLength"]:
        codes.append("min_length")
    max_len = min(v.get("maxLength", default_max or TEXT_HARD_MAX), TEXT_HARD_MAX)
    if n > max_len:
        codes.append("max_length")
    else:  # pattern and format only ever run on answers inside the length limit
        if "pattern" in v and not pattern_search(v["pattern"], s, question_id=q.get("id")):
            codes.append("pattern")
        fmt = v.get("format")
        if q.get("system") == "email":
            fmt = "email"
        if fmt == "email" and not is_email(s):
            codes.append("email")
        elif fmt == "url" and not is_url(s):
            codes.append("url")
        elif fmt == "number" and not is_number_text(s):
            codes.append("number")
    if q.get("system") == "email":
        s = ascii_lower(s)
    return codes, s


def _phone(raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, str) or len(raw) > PHONE_INPUT_MAX:
        return ["invalid"], raw
    e164 = normalize_phone(raw)
    if e164 is None:
        return ["invalid"], strip_text(raw)
    return [], e164


def _link(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, str):
        return ["invalid"], raw
    s = norm_text(raw)
    if text_len(s) > LINK_MAX:
        return ["max_length"], s
    if not is_url(s):
        return ["url"], s
    hint = v.get("domainHint")
    if hint and not host_matches(url_host(s), hint):
        return ["pattern"], s
    return [], s


# ---- numbers and dates ----


def _number(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        return ["invalid"], raw
    n = coerce_number(raw)
    if n is None:
        return ["number"], raw
    codes: list[str] = []
    if "min" in v and n < v["min"]:
        codes.append("min")
    if "max" in v and n > v["max"]:
        codes.append("max")
    if "decimals" in v and decimals_of(n) > v["decimals"]:
        codes.append("decimals")
    return codes, n


def _scale(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        return ["invalid"], raw
    n = coerce_number(raw)
    if n is None or not is_int(n):
        return ["invalid"], raw
    n = int(n)
    if n < 1:
        return ["min"], n
    if n > v.get("scaleMax", SCALE_DEFAULT):
        return ["max"], n
    return [], n


def _date(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, str):
        return ["invalid"], raw
    s = strip_text(raw)
    if not is_iso_date(s):
        return ["invalid"], s
    codes: list[str] = []
    if "minDate" in v and s < v["minDate"]:
        codes.append("min_date")
    if "maxDate" in v and s > v["maxDate"]:
        codes.append("max_date")
    return codes, s


# ---- choices ----


def _option_ids(q: dict[str, Any]) -> list[str]:
    return [o["id"] for o in (q.get("options") or [])]


def _multiple_choice(q: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, dict):
        return ["invalid"], raw
    oid = raw.get("optionId")
    if not isinstance(oid, str):
        return ["invalid"], raw
    oid = strip_text(oid)
    if oid == "other":
        if not q.get("allowOther"):
            return ["invalid_option"], {"optionId": oid}
        other = raw.get("other")
        text = norm_text(other) if isinstance(other, str) else ""
        if text == "":
            return ["required"], {"optionId": "other"}
        if text_len(text) > OTHER_TEXT_MAX:
            return ["max_length"], {"optionId": "other", "other": text}
        return [], {"optionId": "other", "other": text}
    if oid not in _option_ids(q):
        return ["invalid_option"], {"optionId": oid}
    return [], {"optionId": oid}


def _dropdown(q: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, str):
        return ["invalid"], raw
    s = strip_text(raw)
    if s not in _option_ids(q):
        return ["invalid_option"], s
    return [], s


def _checkboxes(q: dict[str, Any], v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        return ["invalid"], raw
    if len(raw) > len(q.get("options") or []) or len(raw) > LIST_MAX:
        return ["invalid"], raw  # more picks than options: duplicates or unknown ids
    codes: list[str] = []
    if len(set(raw)) != len(raw):
        codes.append("invalid")
    ids = _option_ids(q)
    if any(x not in ids for x in raw):
        codes.append("invalid_option")
    if "minSelected" in v and len(raw) < v["minSelected"]:
        codes.append("min_selected")
    if "maxSelected" in v and len(raw) > v["maxSelected"]:
        codes.append("max_selected")
    return codes, list(raw)


def _yes_no(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, bool):
        return ["invalid"], raw
    if v.get("mustBeTrue") and raw is not True:
        return ["must_be_true"], raw
    return [], raw


# ---- files ----


def _extension(name: str) -> str:
    i = name.rfind(".")
    return ascii_lower(name[i + 1 :]) if i >= 0 else ""


def _file_ref(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    name, size = item.get("filename"), item.get("sizeBytes")
    if (
        not isinstance(name, str)
        or name == ""
        or text_len(name) > FILENAME_MAX
        or not is_int(size)
        or size < 0
    ):
        return None
    ref: dict[str, Any] = {"filename": name, "sizeBytes": to_int(size)}
    has_id = False
    for key in ("uploadId", "documentId"):
        value = item.get(key)
        if value is None:
            continue
        if not is_token(value):  # a present but malformed id makes the whole entry invalid
            return None
        ref[key] = value
        has_id = True
    return ref if has_id else None


def _file(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, list) or len(raw) > LIST_MAX:
        return ["invalid"], raw
    refs = [_file_ref(i) for i in raw]
    codes: list[str] = []
    if any(r is None for r in refs):
        codes.append("invalid")
    if len(raw) > v.get("maxFiles", FILE_MAX_FILES_DEFAULT):
        codes.append("max_files")
    allowed: set[str] = set()
    for kind in v.get("accept", FILE_KINDS):
        allowed.update(FILE_EXTENSIONS[kind])
    limit = v.get("maxSizeMb", FILE_MAX_MB_DEFAULT) * MB
    for r in refs:
        if r is None:
            continue
        if _extension(r["filename"]) not in allowed:
            codes.append("file_type")
        if r["sizeBytes"] > limit:
            codes.append("file_size")
    return codes, (raw if any(r is None for r in refs) else refs)


# ---- repeatable groups ----


def _row_text(row: dict[str, Any], key: str, codes: list[str], max_len: int = ROW_TEXT_MAX) -> str:
    value = row.get(key)
    if value is None:
        codes.append("required")
        return ""
    if not isinstance(value, str):
        codes.append("invalid")
        return ""
    s = norm_text(value)
    if s == "":
        codes.append("required")
    elif text_len(s) > max_len:
        codes.append("max_length")
    return s


def _education(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        return ["invalid"], raw
    if len(raw) > ROWS_MAX:
        return ["invalid"], raw
    codes: list[str] = []
    rows: list[dict[str, Any]] = []
    for r in raw:
        degree = _row_text(r, "degree", codes)
        institute = _row_text(r, "institute", codes)
        year = r.get("year")
        if year is None:
            codes.append("required")
        elif not is_int(year) or not YEAR_MIN <= year <= YEAR_MAX:
            codes.append("invalid")
        score = r.get("score")
        if score is None:
            score_text = ""
        elif not isinstance(score, str):
            codes.append("invalid")
            score_text = ""
        else:
            score_text = norm_text(score)
            if text_len(score_text) > SCORE_MAX:
                codes.append("max_length")
        rows.append(
            {
                "degree": degree,
                "institute": institute,
                "year": to_int(year) if is_int(year) else year,
                "score": score_text,
            }
        )
    if "minRows" in v and len(raw) < v["minRows"]:
        codes.append("min_rows")
    return codes, rows


def _experience(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        return ["invalid"], raw
    if len(raw) > ROWS_MAX:
        return ["invalid"], raw
    codes: list[str] = []
    rows: list[dict[str, Any]] = []
    for r in raw:
        company = _row_text(r, "company", codes)
        role = _row_text(r, "role", codes)
        current = r.get("current")
        if current is None:
            current = False
        elif not isinstance(current, bool):
            codes.append("invalid")
            current = False
        start = r.get("from")
        start_text: Any = None
        if _blank_text(start):
            codes.append("required")
        elif not isinstance(start, str) or not is_iso_date(strip_text(start)):
            codes.append("invalid")
        else:
            start_text = strip_text(start)
        end = r.get("to")
        end_text: Any = None
        if _blank_text(end):
            if not current:
                codes.append("required")
        elif current:
            codes.append("invalid")
        elif not isinstance(end, str) or not is_iso_date(strip_text(end)):
            codes.append("invalid")
        else:
            end_text = strip_text(end)
            if start_text is not None and end_text < start_text:
                codes.append("min_date")
        rows.append(
            {
                "company": company,
                "role": role,
                "from": start_text or "",
                "to": end_text,
                "current": current,
            }
        )
    if "minRows" in v and len(raw) < v["minRows"]:
        codes.append("min_rows")
    return codes, rows


def _compensation(v: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    if not isinstance(raw, dict):
        return ["invalid"], raw
    amount = raw.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, int | float | str):
        return ["invalid"], raw
    n = coerce_number(amount)
    if n is None or not is_int(n):
        return ["invalid"], raw
    n = int(n)
    codes: list[str] = []
    if n < 0 or ("min" in v and n < v["min"]):
        codes.append("min")
    if n > COMPENSATION_MAX or ("max" in v and n > v["max"]):
        codes.append("max")
    return codes, {"amount": n}


# ---- entry point ----


def process(q: dict[str, Any], raw: Any) -> tuple[list[str], Any]:
    qtype = q["type"]
    v = q.get("validation") or {}
    if is_empty(qtype, raw):
        return (["required"] if q["required"] else []), EMPTY
    if isinstance(raw, str) and len(raw) > TEXT_HARD_MAX:  # never scan or echo a huge string
        return [("max_length" if qtype in ("short_text", "paragraph", "link") else "invalid")], ""
    system = q.get("system")
    if system == "phone":
        codes, cleaned = _phone(raw)
    elif qtype == "short_text":
        codes, cleaned = _text(q, v, raw, SHORT_TEXT_MAX)
    elif qtype == "paragraph":
        codes, cleaned = _text(q, v, raw, PARAGRAPH_MAX)
    elif qtype == "link":
        codes, cleaned = _link(v, raw)
    elif qtype == "number":
        codes, cleaned = _number(v, raw)
    elif qtype == "linear_scale":
        codes, cleaned = _scale(v, raw)
    elif qtype == "date":
        codes, cleaned = _date(v, raw)
    elif qtype == "multiple_choice":
        codes, cleaned = _multiple_choice(q, raw)
    elif qtype == "dropdown":
        codes, cleaned = _dropdown(q, raw)
    elif qtype == "checkboxes":
        codes, cleaned = _checkboxes(q, v, raw)
    elif qtype == "yes_no":
        codes, cleaned = _yes_no(v, raw)
    elif qtype == "file":
        codes, cleaned = _file(v, raw)
    elif qtype == "education":
        codes, cleaned = _education(v, raw)
    elif qtype == "experience":
        codes, cleaned = _experience(v, raw)
    else:  # compensation
        codes, cleaned = _compensation(v, raw)
    return _dedupe(codes), cleaned


__all__ = ["EMPTY", "is_empty", "process", "is_number"]
