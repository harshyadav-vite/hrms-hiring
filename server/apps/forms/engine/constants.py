"""Names, limits and the error-code list of the form engine (CONTRACTS section 7)."""

from __future__ import annotations

QUESTION_TYPES = (
    "short_text",
    "paragraph",
    "multiple_choice",
    "checkboxes",
    "dropdown",
    "yes_no",
    "number",
    "date",
    "linear_scale",
    "file",
    "link",
    "education",
    "experience",
    "compensation",
)
SYSTEM_FIELDS = ("full_name", "email", "phone", "resume", "declaration")
FILE_KINDS = ("pdf", "jpg", "png", "docx", "xlsx")
FILE_EXTENSIONS = {
    "pdf": ("pdf",),
    "jpg": ("jpg", "jpeg"),
    "png": ("png",),
    "docx": ("docx",),
    "xlsx": ("xlsx",),
}
PII_CLASSES = ("none", "pii", "sensitive_pii")
CONDITION_OPS = (
    "equals",
    "not_equals",
    "in",
    "not_in",
    "contains",
    "gt",
    "gte",
    "lt",
    "lte",
    "is_answered",
    "is_empty",
)
CHECKLIST_TYPES = ("file", "short_text", "date", "yes_no")
CHOICE_TYPES = ("multiple_choice", "checkboxes", "dropdown")
NO_KNOCKOUT_TYPES = ("file", "education", "experience")
FORMATS = ("email", "url", "number")
LAYOUTS = ("single", "stepper")

DEFAULT_SECTION_ID = "sdefault"
DEFAULT_BLOCK = (  # (question id, system field, type)
    ("qfullname", "full_name", "short_text"),
    ("qemail", "email", "short_text"),
    ("qphone", "phone", "short_text"),
    ("qresume", "resume", "file"),
    ("qdeclaration", "declaration", "yes_no"),
)

# Defaults and ceilings (browser and server use the same numbers).
PARAGRAPH_MAX = 2000
SHORT_TEXT_MAX = 500
OTHER_TEXT_MAX = 500
FILE_MAX_MB_DEFAULT = 5
FILE_MAX_MB_LIMIT = 10
FILE_MAX_FILES_DEFAULT = 1
FILE_MAX_FILES_LIMIT = 10
SCALE_DEFAULT = 5
ROWS_MAX = 20
ROW_TEXT_MAX = 200
SCORE_MAX = 20
YEAR_MIN, YEAR_MAX = 1900, 2100
COMPENSATION_MAX = 10_000_000_000
MB = 1024 * 1024

# Hard size caps (M2): nothing a person sends is scanned or stored beyond these.
TEXT_HARD_MAX = 10_000  # any text answer, whatever maxLength says
LINK_MAX = 2000
FILENAME_MAX = 255
ID_TOKEN_MAX = 64  # uploadId / documentId: letters, digits, "_" and "-"
LIST_MAX = 100  # any list answer
PHONE_INPUT_MAX = 40

# Schema size caps (M5), checked by validate_schema.
MAX_SECTIONS = 50
MAX_QUESTIONS = 200
MAX_OPTIONS = 100
MAX_CONDITIONS = 20
MAX_IN_VALUES = 50
MAX_LABEL = 500
MAX_HELP = 2000
MAX_OPTION_SOURCE_NAME = 120  # a master list name (U55)
MAX_DEGREE_SUGGESTIONS = 100  # education question: degree names offered as suggestions (U55)
OPTION_SOURCE_TYPES = ("qualifications", "answerList")

# Error codes of answers (CONTRACTS section 7).
ANSWER_CODES = (
    "required",
    "min_length",
    "max_length",
    "pattern",
    "email",
    "url",
    "number",
    "min",
    "max",
    "decimals",
    "min_selected",
    "max_selected",
    "min_date",
    "max_date",
    "file_type",
    "file_size",
    "max_files",
    "min_rows",
    "must_be_true",
    "invalid_option",
    "invalid",
)
# In a partial (draft) check these completeness rules are not reported.
PARTIAL_SKIPPED = ("required", "min_rows", "min_selected", "must_be_true")

# Error codes of schemas.
SCHEMA_CODES = (
    "schema_version",
    "kind_mismatch",
    "structure",
    "bad_id",
    "duplicate_id",
    "default_block_missing",
    "default_block_invalid",
    "system_misplaced",
    "forbidden_type",
    "file_limit",
    "compensation_pii",
    "condition_ref",
    "condition_value",
    "knockout_invalid",
    "options_required",
    "validation_invalid",
    "invalid_pattern",
    "option_source",
    "schema_too_large",
    "text_too_long",
)
