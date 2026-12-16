import type { FileKind, QuestionType, SystemField } from "../schema";

/** Names, limits and error codes of the form engine (CONTRACTS section 7). Twin of constants.py. */

export const QUESTION_TYPES: readonly QuestionType[] = [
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
];
export const SYSTEM_FIELDS: readonly SystemField[] = [
  "full_name",
  "email",
  "phone",
  "resume",
  "declaration",
];
export const FILE_KINDS: readonly FileKind[] = ["pdf", "jpg", "png", "docx", "xlsx"];
export const FILE_EXTENSIONS: Record<FileKind, readonly string[]> = {
  pdf: ["pdf"],
  jpg: ["jpg", "jpeg"],
  png: ["png"],
  docx: ["docx"],
  xlsx: ["xlsx"],
};
export const PII_CLASSES = ["none", "pii", "sensitive_pii"] as const;
export const CONDITION_OPS = [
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
] as const;
export const CHECKLIST_TYPES: readonly QuestionType[] = ["file", "short_text", "date", "yes_no"];
export const CHOICE_TYPES: readonly QuestionType[] = ["multiple_choice", "checkboxes", "dropdown"];
export const NO_KNOCKOUT_TYPES: readonly QuestionType[] = ["file", "education", "experience"];
export const FORMATS = ["email", "url", "number"] as const;
export const LAYOUTS = ["single", "stepper"] as const;

export const DEFAULT_SECTION_ID = "sdefault";
export const DEFAULT_BLOCK: readonly (readonly [string, SystemField, QuestionType])[] = [
  ["qfullname", "full_name", "short_text"],
  ["qemail", "email", "short_text"],
  ["qphone", "phone", "short_text"],
  ["qresume", "resume", "file"],
  ["qdeclaration", "declaration", "yes_no"],
];

export const PARAGRAPH_MAX = 2000;
export const SHORT_TEXT_MAX = 500;
export const OTHER_TEXT_MAX = 500;
export const FILE_MAX_MB_DEFAULT = 5;
export const FILE_MAX_MB_LIMIT = 10;
export const FILE_MAX_FILES_DEFAULT = 1;
export const FILE_MAX_FILES_LIMIT = 10;
export const SCALE_DEFAULT = 5;
export const ROWS_MAX = 20;
export const ROW_TEXT_MAX = 200;
export const SCORE_MAX = 20;
export const YEAR_MIN = 1900;
export const YEAR_MAX = 2100;
export const COMPENSATION_MAX = 10_000_000_000;
export const MB = 1024 * 1024;

// Hard size caps (nothing a person sends is scanned or stored beyond these).
export const TEXT_HARD_MAX = 10_000;
export const LINK_MAX = 2000;
export const FILENAME_MAX = 255;
export const LIST_MAX = 100;
export const PHONE_INPUT_MAX = 40;

// Schema size caps, checked by validateSchema.
export const MAX_SECTIONS = 50;
export const MAX_QUESTIONS = 200;
export const MAX_OPTIONS = 100;
export const MAX_CONDITIONS = 20;
export const MAX_IN_VALUES = 50;
export const MAX_LABEL = 500;
export const MAX_HELP = 2000;
/** A master list name (U55). */
export const MAX_OPTION_SOURCE_NAME = 120;
/** Education question: degree names offered as suggestions (U55). */
export const MAX_DEGREE_SUGGESTIONS = 100;
export const OPTION_SOURCE_TYPES = ["qualifications", "answerList"] as const;

/** Error codes of answers (CONTRACTS section 7). */
export const ANSWER_CODES = [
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
] as const;
export type AnswerCode = (typeof ANSWER_CODES)[number];

/** In a partial (draft) check these completeness rules are not reported. */
export const PARTIAL_SKIPPED: readonly string[] = [
  "required",
  "min_rows",
  "min_selected",
  "must_be_true",
];

export const SCHEMA_CODES = [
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
] as const;
export type SchemaCode = (typeof SCHEMA_CODES)[number];
