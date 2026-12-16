// Per-type rules of the builder: which validation keys a type has, which condition operators make
// sense for it, what value a condition needs, and what is lost when a question changes type.
import type { ConditionOp, FileKind, Question, QuestionType, Validation } from "../schema";
import {
  CHECKLIST_TYPES as ENGINE_CHECKLIST_TYPES,
  CHOICE_TYPES,
  FILE_KINDS as ENGINE_FILE_KINDS,
  FILE_MAX_FILES_DEFAULT,
  FILE_MAX_FILES_LIMIT,
  FILE_MAX_MB_DEFAULT,
  FILE_MAX_MB_LIMIT,
  LIST_MAX,
  MAX_CONDITIONS,
  MAX_HELP,
  MAX_IN_VALUES,
  MAX_LABEL,
  MAX_OPTIONS,
  MAX_QUESTIONS,
  MAX_SECTIONS,
  NO_KNOCKOUT_TYPES,
  PARAGRAPH_MAX,
  QUESTION_TYPES,
  ROWS_MAX,
  SHORT_TEXT_MAX,
  TEXT_HARD_MAX,
} from "../engine/constants";

export type FormKind = "application" | "checklist";

/** The 14 question types and the 4 a checklist allows come from the engine, so they cannot drift. */
export const APPLICATION_TYPES: QuestionType[] = [...QUESTION_TYPES];
export const CHECKLIST_TYPES: QuestionType[] = [...ENGINE_CHECKLIST_TYPES];

export const TYPE_LABEL: Record<QuestionType, string> = {
  short_text: "Short answer",
  paragraph: "Paragraph",
  multiple_choice: "Multiple choice",
  checkboxes: "Checkboxes",
  dropdown: "Dropdown",
  yes_no: "Yes / No",
  number: "Number",
  date: "Date",
  linear_scale: "Linear scale",
  file: "File upload",
  link: "Link",
  education: "Education block",
  experience: "Experience block",
  compensation: "Compensation",
};

export function typesFor(kind: FormKind): QuestionType[] {
  return kind === "checklist" ? CHECKLIST_TYPES : APPLICATION_TYPES;
}

export const OPTION_TYPES: ReadonlySet<QuestionType> = new Set(CHOICE_TYPES);

export const FILE_KINDS: readonly FileKind[] = ENGINE_FILE_KINDS;
export const FILE_KIND_LABEL: Record<FileKind, string> = {
  pdf: "PDF",
  jpg: "JPG",
  png: "PNG",
  docx: "DOCX",
  xlsx: "XLSX",
};

type ValidationKey = keyof Validation;

/** The validation keys each type owns (plan "Tab 2" table). Anything else is dropped on a type change. */
export const VALIDATION_KEYS: Record<QuestionType, readonly ValidationKey[]> = {
  short_text: ["minLength", "maxLength", "pattern", "patternMessage", "format"],
  paragraph: ["maxLength"],
  multiple_choice: [],
  checkboxes: ["minSelected", "maxSelected"],
  dropdown: [],
  yes_no: [],
  number: ["min", "max", "decimals"],
  date: ["minDate", "maxDate"],
  linear_scale: ["scaleMax", "minLabel", "maxLabel"],
  file: ["accept", "maxSizeMb", "maxFiles"],
  link: ["domainHint"],
  education: ["minRows"],
  experience: ["minRows"],
  compensation: [],
};

export const DEFAULT_PARAGRAPH_MAX = PARAGRAPH_MAX;
export const DEFAULT_SHORT_TEXT_MAX = SHORT_TEXT_MAX;
export const DEFAULT_FILE_MAX_MB = FILE_MAX_MB_DEFAULT;
export const MAX_FILE_MB = FILE_MAX_MB_LIMIT;
export const DEFAULT_MAX_FILES = FILE_MAX_FILES_DEFAULT;

/** The default `maxLength` the engine applies to a text type that has none (AS-104). */
export function defaultMaxLength(type: QuestionType): number | undefined {
  return type === "short_text" ? DEFAULT_SHORT_TEXT_MAX : type === "paragraph" ? DEFAULT_PARAGRAPH_MAX : undefined;
}

/** Validation a brand-new question of this type starts with (CONTRACTS section 7 defaults). */
export function defaultValidation(type: QuestionType): Validation | undefined {
  switch (type) {
    case "short_text":
      return { maxLength: DEFAULT_SHORT_TEXT_MAX };
    case "paragraph":
      return { maxLength: DEFAULT_PARAGRAPH_MAX };
    case "file":
      return { accept: ["pdf"], maxSizeMb: DEFAULT_FILE_MAX_MB, maxFiles: DEFAULT_MAX_FILES };
    case "linear_scale":
      return { scaleMax: 5 };
    default:
      return undefined;
  }
}

// ---- condition operators ---------------------------------------------------------------------------

export type ValueKind = "none" | "text" | "number" | "boolean" | "option" | "options" | "date";

export const OP_LABEL: Record<ConditionOp, string> = {
  equals: "is",
  not_equals: "is not",
  in: "is any of",
  not_in: "is none of",
  contains: "contains",
  gt: "is greater than",
  gte: "is at least",
  lt: "is less than",
  lte: "is at most",
  is_answered: "is answered",
  is_empty: "is empty",
};

const OPS_BY_TYPE: Record<QuestionType, ConditionOp[]> = {
  short_text: ["equals", "not_equals", "contains", "is_answered", "is_empty"],
  paragraph: ["contains", "is_answered", "is_empty"],
  link: ["equals", "not_equals", "contains", "is_answered", "is_empty"],
  multiple_choice: ["equals", "not_equals", "in", "not_in", "is_answered", "is_empty"],
  dropdown: ["equals", "not_equals", "in", "not_in", "is_answered", "is_empty"],
  checkboxes: ["contains", "is_answered", "is_empty"],
  yes_no: ["equals", "not_equals", "is_answered", "is_empty"],
  number: ["equals", "not_equals", "gt", "gte", "lt", "lte", "is_answered", "is_empty"],
  date: ["equals", "not_equals", "gt", "gte", "lt", "lte", "is_answered", "is_empty"],
  linear_scale: ["equals", "not_equals", "gt", "gte", "lt", "lte", "is_answered", "is_empty"],
  compensation: ["gt", "gte", "lt", "lte", "is_answered", "is_empty"],
  file: ["is_answered", "is_empty"],
  education: ["is_answered", "is_empty"],
  experience: ["is_answered", "is_empty"],
};

/** Operators offered for a question type (the "Show only if" and knockout pickers). */
export function opsFor(type: QuestionType): ConditionOp[] {
  return OPS_BY_TYPE[type];
}

export function opIsValidFor(type: QuestionType, op: ConditionOp): boolean {
  return OPS_BY_TYPE[type].includes(op);
}

export function valueKind(type: QuestionType, op: ConditionOp): ValueKind {
  if (op === "is_answered" || op === "is_empty") return "none";
  switch (type) {
    case "multiple_choice":
    case "dropdown":
      return op === "in" || op === "not_in" ? "options" : "option";
    case "checkboxes":
      return "option";
    case "yes_no":
      return "boolean";
    case "number":
    case "linear_scale":
    case "compensation":
      return "number";
    case "date":
      return "date";
    default:
      return "text";
  }
}

/** Knockout flags are for answers a rule can read; uploads and repeatable blocks cannot be flagged. */
export function canKnockout(type: QuestionType): boolean {
  return !NO_KNOCKOUT_TYPES.includes(type);
}

// ---- type changes ---------------------------------------------------------------------------------

function hasValue(v: unknown): boolean {
  if (v === undefined || v === null) return false;
  if (typeof v === "string") return v.trim() !== "";
  return true;
}

export interface Conversion {
  question: Question;
  /** Plain-English list of what the change throws away (empty = nothing of value is lost). */
  lost: string[];
}

/**
 * Change a question's type. Compatible fields are kept, the rest dropped. `lost` names what the user
 * entered that no longer applies, so the UI can ask before throwing it away.
 */
export function convertQuestion(q: Question, to: QuestionType): Conversion {
  if (q.type === to) return { question: q, lost: [] };
  const lost: string[] = [];
  const next: Question = { ...q, type: to };

  // validation: keep keys the new type owns, drop the rest
  const keep = new Set<string>(VALIDATION_KEYS[to]);
  const kept: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(q.validation ?? {})) {
    if (keep.has(key)) kept[key] = value;
    // an untouched default length (500 / 2000) is not something the author wrote
    else if (hasValue(value) && !(key === "maxLength" && value === defaultMaxLength(q.type))) lost.push(`validation "${key}"`);
  }
  for (const [key, value] of Object.entries(defaultValidation(to) ?? {})) {
    if (!(key in kept)) kept[key] = value;
  }
  // moving between short answer and paragraph: an untouched default length becomes the new type's default
  const fromDefault = defaultMaxLength(q.type);
  const toDefault = defaultMaxLength(to);
  if (fromDefault !== undefined && toDefault !== undefined && kept["maxLength"] === fromDefault) kept["maxLength"] = toDefault;
  if (Object.keys(kept).length > 0) next.validation = kept as Validation;
  else delete next.validation;

  // options
  if (!OPTION_TYPES.has(to)) {
    if (q.options && q.options.some((o) => o.label.trim() !== "")) lost.push("the answer options");
    delete next.options;
    delete next.optionSource;
  }
  if (to !== "education" && q.degreeSuggestions && q.degreeSuggestions.length > 0) lost.push("the degree suggestions");
  if (to !== "education") delete next.degreeSuggestions;
  if (to !== "multiple_choice" && q.allowOther) {
    lost.push('the "Other" option');
    delete next.allowOther;
  }

  // knockout: needs a readable answer and an operator that fits the new type
  if (q.knockout) {
    if (!canKnockout(to) || !opIsValidFor(to, q.knockout.op)) {
      lost.push("the knockout rule");
      next.knockout = null;
    } else if (valueKind(q.type, q.knockout.op) !== valueKind(to, q.knockout.op)) {
      lost.push("the knockout rule's value");
      next.knockout = { op: q.knockout.op, label: q.knockout.label };
    }
  }

  // compensation is always sensitive (F12)
  if (to === "compensation") next.pii = "sensitive_pii";
  else if (q.type === "compensation" && q.pii === "sensitive_pii") next.pii = "none";

  return { question: next, lost };
}

// ---- size and value limits -------------------------------------------------------------------------
// Every number that the engine enforces is imported from the engine (`../engine/constants`), never
// copied, so the builder and `validateSchema` cannot disagree. Only builder-only bounds are local.
export const LIMITS = {
  sections: MAX_SECTIONS,
  questionsTotal: MAX_QUESTIONS,
  options: MAX_OPTIONS,
  conditions: MAX_CONDITIONS,
  inValues: MAX_IN_VALUES,
  /** Titles, question wording, option text, knockout label, pattern message, scale labels, domain hint. */
  label: MAX_LABEL,
  /** Help text and section description. */
  help: MAX_HELP,
  /** Text a condition or knockout compares with (the longest short answer). */
  textValue: SHORT_TEXT_MAX,
  /** Most characters any `minLength` / `maxLength` may ask for. */
  textMaxLength: TEXT_HARD_MAX,
  maxFiles: FILE_MAX_FILES_LIMIT,
  maxRows: ROWS_MAX,
  selected: LIST_MAX,
  // builder-only bounds
  decimals: 6,
  numberAbs: 1e12,
} as const;
