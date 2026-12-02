"""Excel and CSV question import (F09) for the form and checklist builders.

One row per question: ``section, type, label, required, options, help, validation``. The parse
writes nothing: it returns sections of new questions (every id is made here, so nothing a file
says can collide with or impersonate an existing id) plus a verdict per row. The builder merges the
sections into the draft, and the draft is saved and validated like any other edit.

Safety: the file goes through the same reader as every other import (zip bomb limits, content
sniff, formulas read as *text* and never evaluated, row and column caps); sizes are bounded again
here (rows, label, help, options); control characters are removed. Text that starts with ``= + - @``
stays plain data and is escaped by the template writer and the exporters when it goes back into a
spreadsheet.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import secrets
from types import SimpleNamespace
from typing import Any

from apps.forms.engine import default_application_schema, validate_schema
from apps.forms.engine.constants import (
    CHECKLIST_TYPES,
    FILE_KINDS,
    MAX_HELP,
    MAX_LABEL,
    MAX_OPTIONS,
    MAX_QUESTIONS,
    MAX_SECTIONS,
    QUESTION_TYPES,
)
from core import importer
from core.errors import ValidationFailed

COLUMNS = ("section", "type", "label", "required", "options", "help", "validation")
MAX_FILE_BYTES = importer.MAX_FILE_BYTES

_HEADER_ALIASES = {
    "section": "section",
    "sectiontitle": "section",
    "type": "type",
    "questiontype": "type",
    "label": "label",
    "question": "label",
    "title": "label",
    "item": "label",
    "document": "label",
    "required": "required",
    "mandatory": "required",
    "options": "options",
    "choices": "options",
    "help": "help",
    "helptext": "help",
    "description": "help",
    "validation": "validation",
    "validations": "validation",
    "rules": "validation",
}

_TYPE_ALIASES = {
    "shorttext": "short_text",
    "shortanswer": "short_text",
    "text": "short_text",
    "singleline": "short_text",
    "paragraph": "paragraph",
    "longanswer": "paragraph",
    "longtext": "paragraph",
    "multiplechoice": "multiple_choice",
    "radio": "multiple_choice",
    "singlechoice": "multiple_choice",
    "checkboxes": "checkboxes",
    "checkbox": "checkboxes",
    "multiselect": "checkboxes",
    "multipleselect": "checkboxes",
    "dropdown": "dropdown",
    "dropdownlist": "dropdown",
    "select": "dropdown",
    "yesno": "yes_no",
    "yesorno": "yes_no",
    "boolean": "yes_no",
    "number": "number",
    "numeric": "number",
    "date": "date",
    "linearscale": "linear_scale",
    "scale": "linear_scale",
    "rating": "linear_scale",
    "file": "file",
    "fileupload": "file",
    "upload": "file",
    "attachment": "file",
    "link": "link",
    "url": "link",
    "website": "link",
    "education": "education",
    "experience": "experience",
    "workexperience": "experience",
    "compensation": "compensation",
    "salary": "compensation",
    "expectedctc": "compensation",
    "expectedsalary": "compensation",
    "ctc": "compensation",
}
CHOICE = {"multiple_choice", "checkboxes", "dropdown"}

_INT_KEYS = {
    "minlength": "minLength",
    "maxlength": "maxLength",
    "minselected": "minSelected",
    "maxselected": "maxSelected",
    "decimals": "decimals",
    "scalemax": "scaleMax",
    "maxsizemb": "maxSizeMb",
    "maxfiles": "maxFiles",
    "minrows": "minRows",
}
_NUM_KEYS = {"min": "min", "max": "max"}
_STR_KEYS = {
    "pattern": "pattern",
    "patternmessage": "patternMessage",
    "format": "format",
    "mindate": "minDate",
    "maxdate": "maxDate",
    "minlabel": "minLabel",
    "maxlabel": "maxLabel",
    "domainhint": "domainHint",
}
_DATE_KEYS = {"minDate", "maxDate"}
_LIST_KEYS = {"accept": "accept"}
_BOOL_KEYS = {"musttrue": "mustBeTrue", "mustbetrue": "mustBeTrue"}

_YES = {"yes", "y", "true", "1", "required"}
_NO = {"no", "n", "false", "0", ""}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def new_id(prefix: str, taken: set[str]) -> str:
    while True:
        value = prefix + "".join(secrets.choice(_ALPHABET) for _ in range(9))
        if value not in taken:
            taken.add(value)
            return value


def _text(value: Any) -> str:
    """A cell as plain text: no control characters, tabs and line breaks become spaces."""
    if value is None:
        return ""
    text = str(value).replace("\t", " ").replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL.sub("", text).strip()


def _example_rows(kind: str) -> list[list[str]]:
    if kind == "checklist":
        return [
            [
                "Identity",
                "file",
                "PAN card",
                "yes",
                "",
                "Clear scan or photo",
                "accept=pdf,jpg;maxSizeMb=5",
            ]
        ]
    return [
        [
            "About you",
            "multiple_choice",
            "Notice period",
            "yes",
            "Immediate; 15 days; 30 days; 60 days",
            "Choose the closest",
            "",
        ]
    ]


def allowed_types(kind: str) -> tuple[str, ...]:
    return tuple(CHECKLIST_TYPES) if kind == "checklist" else tuple(QUESTION_TYPES)


# --- one row -----------------------------------------------------------------------------------


def _to_iso(value: str) -> str:
    match = _DMY.match(value)
    if match:
        d, m, y = (int(g) for g in match.groups())
        try:
            return dt.date(y, m, d).isoformat()
        except ValueError:
            return value
    return value


def parse_validation(text: str, errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not text:
        return out
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            errors.append(f'Validation "{part}" needs the form key=value.')
            continue
        raw_key, _, raw_value = part.partition("=")
        key, value = _key(raw_key), raw_value.strip()
        if key in _INT_KEYS:
            name = _INT_KEYS[key]
            try:
                out[name] = int(value)
            except ValueError:
                errors.append(f"Validation {name} must be a whole number.")
        elif key in _NUM_KEYS:
            name = _NUM_KEYS[key]
            try:
                number = float(value)
                out[name] = int(number) if number.is_integer() else number
            except ValueError:
                errors.append(f"Validation {name} must be a number.")
        elif key in _STR_KEYS:
            name = _STR_KEYS[key]
            out[name] = _to_iso(value) if name in _DATE_KEYS else value
        elif key in _LIST_KEYS:
            kinds = [k for k in re.split(r"[,|\s]+", value.lower()) if k]
            kinds = ["jpg" if k == "jpeg" else k for k in kinds]
            bad = [k for k in kinds if k not in FILE_KINDS]
            if bad or not kinds:
                errors.append(f"Validation accept must list {', '.join(FILE_KINDS)}.")
            else:
                out["accept"] = kinds
        elif key in _BOOL_KEYS:
            lowered = value.lower()
            if lowered in _YES:
                out[_BOOL_KEYS[key]] = True
            elif lowered in _NO:
                out[_BOOL_KEYS[key]] = False
            else:
                errors.append("Validation mustBeTrue must be yes or no.")
        else:
            errors.append(f'Validation "{raw_key.strip()}" is not a known setting.')
    return out


def _defaults(qtype: str) -> dict[str, Any]:
    if qtype == "short_text":
        return {"maxLength": 500}
    if qtype == "paragraph":
        return {"maxLength": 2000}
    if qtype == "file":
        return {"accept": ["pdf"], "maxSizeMb": 5, "maxFiles": 1}
    if qtype == "linear_scale":
        return {"scaleMax": 5}
    return {}


def _build_question(row: dict[str, Any], kind: str, errors: list[str]) -> dict | None:
    raw_type = _text(row.get("type"))
    qtype = _TYPE_ALIASES.get(_key(raw_type))
    if qtype is None:
        errors.append(f'Type "{raw_type}" is not known.' if raw_type else "Type is required.")
    elif qtype not in allowed_types(kind):
        errors.append(
            f'Type "{raw_type}" is not available in a document checklist (use '
            f"{', '.join(CHECKLIST_TYPES)})."
        )
        qtype = None
    label = _text(row.get("label"))
    if not label:
        errors.append("Label is required.")
    elif len(label) > MAX_LABEL:
        errors.append(f"Label is longer than {MAX_LABEL} characters.")
    help_text = _text(row.get("help"))
    if len(help_text) > MAX_HELP:
        errors.append(f"Help is longer than {MAX_HELP} characters.")
    required_raw = _text(row.get("required")).lower()
    if required_raw in _YES:
        required = True
    elif required_raw in _NO:
        required = False
    else:
        required = False
        errors.append("Required must be yes or no.")

    options: list[str] = []
    allow_other = False
    option_text = _text(row.get("options"))
    if option_text:
        for part in option_text.split(";"):
            part = part.strip()
            if part:
                options.append(part)
    if qtype in CHOICE:
        if qtype == "multiple_choice" and options and options[-1].lower() == "other":
            options.pop()
            allow_other = True
        if not options and not allow_other:
            errors.append("Add at least one option, separated by semicolons.")
        if len(options) > MAX_OPTIONS:
            errors.append(f"At most {MAX_OPTIONS} options.")
        if any(len(o) > MAX_LABEL for o in options):
            errors.append(f"An option is longer than {MAX_LABEL} characters.")
    elif qtype is not None and options:
        errors.append("Only multiple choice, checkboxes and dropdown take options.")

    validation = parse_validation(_text(row.get("validation")), errors)
    if qtype is None or not label:
        return None
    merged = {**_defaults(qtype), **validation}
    question: dict[str, Any] = {
        "id": "",
        "type": qtype,
        "label": label,
        "required": required,
        "pii": "sensitive_pii" if qtype == "compensation" else "none",
    }
    if help_text:
        question["help"] = help_text
    if qtype in CHOICE:
        question["options"] = [{"id": "", "label": o} for o in options]
    if allow_other:
        question["allowOther"] = True
    if merged:
        question["validation"] = merged
    return question


# --- the sheet -------------------------------------------------------------------------------


def read_table(filename: str, content: bytes, kind: str) -> list[dict[str, Any]]:
    """Rows of the file as ``{column: value}`` using our column names. Raises ``ValidationFailed``
    for a file that is too big, not really a spreadsheet, or missing the type or label column."""
    example = _example_rows(kind)[0]
    spec = SimpleNamespace(columns=[SimpleNamespace(example=e) for e in example])
    parsed = importer.parse_upload(filename, content, spec)  # type: ignore[arg-type]
    mapping: dict[str, str] = {}
    for header in parsed["headers"]:
        name = _HEADER_ALIASES.get(_key(str(header)))
        if name and name not in mapping.values():
            mapping[str(header)] = name
    missing = [c for c in ("type", "label") if c not in mapping.values()]
    if missing:
        raise ValidationFailed(
            "The first row must have these column names: " + ", ".join(COLUMNS) + ".",
            code="VALIDATION_ERROR",
            field_errors={"file": [f"Missing column: {', '.join(missing)}."]},
        )
    rows = [{mapping[h]: v for h, v in row.items() if h in mapping} for row in parsed["rows"]]
    if len(rows) > MAX_QUESTIONS:
        raise ValidationFailed(
            f"A form can have at most {MAX_QUESTIONS} questions. Split the file and import in "
            "parts.",
            code="TOO_MANY_ROWS",
        )
    return rows


def _row_problems(question: dict, kind: str) -> list[str]:
    """Engine verdict on one question on its own (ids filled with throw-away values)."""
    taken: set[str] = set()
    probe = _with_ids(question, taken)
    sections = [{"id": new_id("s", taken), "title": "Imported", "items": [probe]}]
    if kind == "application":
        sections.insert(0, default_application_schema("Declaration")["sections"][0])
    schema = {
        "schemaVersion": 1,
        "kind": kind,
        "settings": {"layout": "single"},
        "sections": sections,
    }
    return [p["message"] for p in validate_schema(schema, kind=kind)]


def _with_ids(question: dict, taken: set[str]) -> dict:
    out = dict(question)
    out["id"] = new_id("q", taken)
    if "options" in out:
        out["options"] = [{"id": new_id("o", taken), "label": o["label"]} for o in out["options"]]
    return out


def parse_questions(filename: str, content: bytes, kind: str) -> dict:
    """The import verdict: ``{"sections": [...], "rows": [{index, ok, errors}], ...}``."""
    if kind not in ("application", "checklist"):
        raise ValidationFailed("Unknown form kind.", field_errors={"kind": ["Unknown kind."]})
    rows = read_table(filename, content, kind)
    taken: set[str] = set()
    sections: list[dict] = []
    by_title: dict[str, dict] = {}
    verdicts: list[dict] = []
    last_title = "Documents" if kind == "checklist" else "Questions"
    imported = 0
    for number, row in enumerate(rows, start=1):
        errors: list[str] = []
        title = _text(row.get("section")) or last_title
        if len(title) > MAX_LABEL:
            errors.append(f"Section is longer than {MAX_LABEL} characters.")
        question = _build_question(row, kind, errors)
        if question is not None and not errors:
            errors.extend(_row_problems(question, kind))
        if title.lower() not in by_title and len(by_title) >= MAX_SECTIONS - 1:
            errors.append(f"At most {MAX_SECTIONS - 1} sections can be imported.")
        if errors or question is None:
            verdicts.append({"index": number, "ok": False, "errors": errors})
            continue
        last_title = title
        section = by_title.get(title.lower())
        if section is None:
            section = {"id": new_id("s", taken), "title": title, "items": []}
            by_title[title.lower()] = section
            sections.append(section)
        section["items"].append(_with_ids(question, taken))
        imported += 1
        verdicts.append({"index": number, "ok": True, "errors": []})
    return {
        "kind": kind,
        "sections": sections,
        "rows": verdicts,
        "imported": imported,
        "skipped": len(verdicts) - imported,
    }


# --- the template download ------------------------------------------------------------------


def _safe_cell(value: str) -> str:
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def build_template(kind: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.worksheet.datavalidation import DataValidation

    types = allowed_types(kind)
    book = Workbook()
    sheet = book.active
    sheet.title = "Documents" if kind == "checklist" else "Questions"
    sheet.append(list(COLUMNS))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in _example_rows(kind):
        sheet.append([_safe_cell(v) for v in row])
    for letter, width in zip("ABCDEFG", (22, 18, 40, 10, 40, 40, 40), strict=True):
        sheet.column_dimensions[letter].width = width
    dropdown = DataValidation(type="list", formula1='"' + ",".join(types) + '"', allow_blank=True)
    sheet.add_data_validation(dropdown)
    dropdown.add("B2:B1000")
    yes_no = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    sheet.add_data_validation(yes_no)
    yes_no.add("D2:D1000")

    guide = book.create_sheet("Columns")
    guide.append(["Column", "What to write"])
    for cell in guide[1]:
        cell.font = Font(bold=True)
    for name, text in (
        (
            "section",
            "Section name. Rows with the same name are grouped; blank repeats the one above.",
        ),
        ("type", "One of: " + ", ".join(types) + ". Plain names such as Short answer also work."),
        ("label", "The question or document name (up to 500 characters)."),
        ("required", "yes or no (blank means no)."),
        (
            "options",
            "For multiple choice, checkboxes and dropdown: options separated by ;. "
            "A last option called Other turns on the Other box for multiple choice.",
        ),
        ("help", "Optional text shown under the question."),
        (
            "validation",
            "Optional key=value pairs separated by ;, for example "
            "maxLength=200;pattern=^[A-Z]+$ or accept=pdf,jpg;maxSizeMb=5.",
        ),
    ):
        guide.append([name, text])
    guide.column_dimensions["A"].width = 14
    guide.column_dimensions["B"].width = 110
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
