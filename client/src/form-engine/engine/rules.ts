import type { Question, Validation } from "../schema";
import {
  COMPENSATION_MAX,
  FILENAME_MAX,
  LINK_MAX,
  LIST_MAX,
  PHONE_INPUT_MAX,
  TEXT_HARD_MAX,
  FILE_EXTENSIONS,
  FILE_KINDS,
  FILE_MAX_FILES_DEFAULT,
  FILE_MAX_MB_DEFAULT,
  MB,
  OTHER_TEXT_MAX,
  PARAGRAPH_MAX,
  ROWS_MAX,
  ROW_TEXT_MAX,
  SCALE_DEFAULT,
  SCORE_MAX,
  SHORT_TEXT_MAX,
  YEAR_MAX,
  YEAR_MIN,
} from "./constants";
import { patternSearch } from "./pattern";
import { normalizePhone } from "./phone";
import {
  asciiLower,
  coerceNumber,
  decimalsOf,
  hostMatches,
  isEmail,
  isInt,
  isIsoDate,
  isNumberText,
  isRec,
  isToken,
  isUrl,
  normText,
  stripText,
  textLen,
  urlHost,
  type Rec,
} from "./values";

/**
 * Per-type answer rules: `processAnswer(question, raw)` returns the error codes and the cleaned value
 * (EMPTY when nothing was answered). Twin of `server/apps/forms/engine/rules.py`; read that file's
 * header for the rules. Both are checked against the same vectors.
 */
export const EMPTY: unique symbol = Symbol("empty");
export type Cleaned = unknown;
export interface Processed {
  codes: string[];
  cleaned: Cleaned;
}

const out = (codes: string[], cleaned: Cleaned): Processed => ({ codes, cleaned });

function blankText(v: unknown): boolean {
  return v === null || v === undefined || (typeof v === "string" && stripText(v) === "");
}

/** Is this raw answer "not answered" for this question type? (False for false, 0 and "other".) */
export function isEmptyAnswer(qtype: string, raw: unknown): boolean {
  switch (qtype) {
    case "short_text":
    case "paragraph":
    case "link":
    case "number":
    case "date":
    case "linear_scale":
    case "dropdown":
      return blankText(raw);
    case "yes_no":
      return raw === null || raw === undefined;
    case "checkboxes":
    case "file":
    case "education":
    case "experience":
      return raw === null || raw === undefined || (Array.isArray(raw) && raw.length === 0);
    case "multiple_choice":
      if (raw === null || raw === undefined) return true;
      return isRec(raw) && blankText(raw.optionId);
    case "compensation":
      if (raw === null || raw === undefined) return true;
      return isRec(raw) && blankText(raw.amount);
    default:
      return raw === null || raw === undefined;
  }
}

function dedupe(codes: string[]): string[] {
  return codes.filter((c, i) => codes.indexOf(c) === i);
}

// ---- text ----

function text(q: Question, v: Validation, raw: unknown, defaultMax: number | null): Processed {
  if (typeof raw !== "string") return out(["invalid"], raw);
  let s = normText(raw);
  const codes: string[] = [];
  const n = textLen(s);
  if (v.minLength !== undefined && n < v.minLength) codes.push("min_length");
  const maxLen = Math.min(v.maxLength ?? defaultMax ?? TEXT_HARD_MAX, TEXT_HARD_MAX);
  if (n > maxLen) codes.push("max_length");
  else {
    // pattern and format only ever run on answers inside the length limit
    if (v.pattern !== undefined && !patternSearch(v.pattern, s)) codes.push("pattern");
    const fmt = q.system === "email" ? "email" : v.format;
    if (fmt === "email" && !isEmail(s)) codes.push("email");
    else if (fmt === "url" && !isUrl(s)) codes.push("url");
    else if (fmt === "number" && !isNumberText(s)) codes.push("number");
  }
  if (q.system === "email") s = asciiLower(s);
  return out(codes, s);
}

function phone(raw: unknown): Processed {
  if (typeof raw !== "string" || raw.length > PHONE_INPUT_MAX) return out(["invalid"], raw);
  const e164 = normalizePhone(raw);
  if (e164 === null) return out(["invalid"], stripText(raw));
  return out([], e164);
}

function link(v: Validation, raw: unknown): Processed {
  if (typeof raw !== "string") return out(["invalid"], raw);
  const s = normText(raw);
  if (textLen(s) > LINK_MAX) return out(["max_length"], s);
  if (!isUrl(s)) return out(["url"], s);
  if (v.domainHint && !hostMatches(urlHost(s), v.domainHint)) return out(["pattern"], s);
  return out([], s);
}

// ---- numbers and dates ----

function number(v: Validation, raw: unknown): Processed {
  if (typeof raw !== "number" && typeof raw !== "string") return out(["invalid"], raw);
  const n = coerceNumber(raw);
  if (n === null) return out(["number"], raw);
  const codes: string[] = [];
  if (v.min !== undefined && n < v.min) codes.push("min");
  if (v.max !== undefined && n > v.max) codes.push("max");
  if (v.decimals !== undefined && decimalsOf(n) > v.decimals) codes.push("decimals");
  return out(codes, n);
}

function scale(v: Validation, raw: unknown): Processed {
  if (typeof raw !== "number" && typeof raw !== "string") return out(["invalid"], raw);
  const n = coerceNumber(raw);
  if (n === null || !Number.isInteger(n)) return out(["invalid"], raw);
  if (n < 1) return out(["min"], n);
  if (n > (v.scaleMax ?? SCALE_DEFAULT)) return out(["max"], n);
  return out([], n);
}

function date(v: Validation, raw: unknown): Processed {
  if (typeof raw !== "string") return out(["invalid"], raw);
  const s = stripText(raw);
  if (!isIsoDate(s)) return out(["invalid"], s);
  const codes: string[] = [];
  if (v.minDate !== undefined && s < v.minDate) codes.push("min_date");
  if (v.maxDate !== undefined && s > v.maxDate) codes.push("max_date");
  return out(codes, s);
}

// ---- choices ----

function optionIds(q: Question): string[] {
  return (q.options ?? []).map((o) => o.id);
}

function multipleChoice(q: Question, raw: unknown): Processed {
  if (!isRec(raw)) return out(["invalid"], raw);
  const oidRaw = raw.optionId;
  if (typeof oidRaw !== "string") return out(["invalid"], raw);
  const oid = stripText(oidRaw);
  if (oid === "other") {
    if (!q.allowOther) return out(["invalid_option"], { optionId: oid });
    const t = typeof raw.other === "string" ? normText(raw.other) : "";
    if (t === "") return out(["required"], { optionId: "other" });
    if (textLen(t) > OTHER_TEXT_MAX) return out(["max_length"], { optionId: "other", other: t });
    return out([], { optionId: "other", other: t });
  }
  if (!optionIds(q).includes(oid)) return out(["invalid_option"], { optionId: oid });
  return out([], { optionId: oid });
}

function dropdown(q: Question, raw: unknown): Processed {
  if (typeof raw !== "string") return out(["invalid"], raw);
  const s = stripText(raw);
  if (!optionIds(q).includes(s)) return out(["invalid_option"], s);
  return out([], s);
}

function checkboxes(q: Question, v: Validation, raw: unknown): Processed {
  if (!Array.isArray(raw) || !raw.every((x) => typeof x === "string")) {
    return out(["invalid"], raw);
  }
  const items = raw as string[];
  if (items.length > (q.options ?? []).length || items.length > LIST_MAX) {
    return out(["invalid"], raw);
  }
  const codes: string[] = [];
  if (new Set(items).size !== items.length) codes.push("invalid");
  const ids = optionIds(q);
  if (items.some((x) => !ids.includes(x))) codes.push("invalid_option");
  if (v.minSelected !== undefined && items.length < v.minSelected) codes.push("min_selected");
  if (v.maxSelected !== undefined && items.length > v.maxSelected) codes.push("max_selected");
  return out(codes, [...items]);
}

function yesNo(v: Validation, raw: unknown): Processed {
  if (typeof raw !== "boolean") return out(["invalid"], raw);
  if (v.mustBeTrue && raw !== true) return out(["must_be_true"], raw);
  return out([], raw);
}

// ---- files ----

function extension(name: string): string {
  const i = name.lastIndexOf(".");
  return i >= 0 ? asciiLower(name.slice(i + 1)) : "";
}

function fileRef(item: unknown): Rec | null {
  if (!isRec(item)) return null;
  const name = item.filename;
  const size = item.sizeBytes;
  if (
    typeof name !== "string" ||
    name === "" ||
    textLen(name) > FILENAME_MAX ||
    !isInt(size) ||
    size < 0
  ) {
    return null;
  }
  const ref: Rec = { filename: name, sizeBytes: size };
  let hasId = false;
  for (const key of ["uploadId", "documentId"]) {
    const value = item[key];
    if (value === null || value === undefined) continue;
    if (!isToken(value)) return null; // a present but malformed id makes the whole entry invalid
    ref[key] = value;
    hasId = true;
  }
  return hasId ? ref : null;
}

function file(v: Validation, raw: unknown): Processed {
  if (!Array.isArray(raw) || raw.length > LIST_MAX) return out(["invalid"], raw);
  const refs = raw.map(fileRef);
  const codes: string[] = [];
  const anyBad = refs.some((r) => r === null);
  if (anyBad) codes.push("invalid");
  if (raw.length > (v.maxFiles ?? FILE_MAX_FILES_DEFAULT)) codes.push("max_files");
  const allowed = new Set<string>();
  for (const kind of v.accept ?? FILE_KINDS) for (const e of FILE_EXTENSIONS[kind]) allowed.add(e);
  const limit = (v.maxSizeMb ?? FILE_MAX_MB_DEFAULT) * MB;
  for (const r of refs) {
    if (r === null) continue;
    if (!allowed.has(extension(r.filename as string))) codes.push("file_type");
    if ((r.sizeBytes as number) > limit) codes.push("file_size");
  }
  return out(codes, anyBad ? raw : refs);
}

// ---- repeatable groups ----

function rowText(row: Rec, key: string, codes: string[], maxLen: number = ROW_TEXT_MAX): string {
  const value = row[key];
  if (value === null || value === undefined) {
    codes.push("required");
    return "";
  }
  if (typeof value !== "string") {
    codes.push("invalid");
    return "";
  }
  const s = normText(value);
  if (s === "") codes.push("required");
  else if (textLen(s) > maxLen) codes.push("max_length");
  return s;
}

function education(v: Validation, raw: unknown): Processed {
  if (!Array.isArray(raw) || !raw.every(isRec)) return out(["invalid"], raw);
  if (raw.length > ROWS_MAX) return out(["invalid"], raw);
  const codes: string[] = [];
  const rows: Rec[] = [];
  for (const r of raw as Rec[]) {
    const degree = rowText(r, "degree", codes);
    const institute = rowText(r, "institute", codes);
    const year = r.year;
    if (year === null || year === undefined) codes.push("required");
    else if (!isInt(year) || year < YEAR_MIN || year > YEAR_MAX) codes.push("invalid");
    const score = r.score;
    let scoreText = "";
    if (score === null || score === undefined) scoreText = "";
    else if (typeof score !== "string") codes.push("invalid");
    else {
      scoreText = normText(score);
      if (textLen(scoreText) > SCORE_MAX) codes.push("max_length");
    }
    rows.push({ degree, institute, year: year ?? null, score: scoreText });
  }
  if (v.minRows !== undefined && raw.length < v.minRows) codes.push("min_rows");
  return out(codes, rows);
}

function experience(v: Validation, raw: unknown): Processed {
  if (!Array.isArray(raw) || !raw.every(isRec)) return out(["invalid"], raw);
  if (raw.length > ROWS_MAX) return out(["invalid"], raw);
  const codes: string[] = [];
  const rows: Rec[] = [];
  for (const r of raw as Rec[]) {
    const company = rowText(r, "company", codes);
    const role = rowText(r, "role", codes);
    let current: boolean;
    if (r.current === null || r.current === undefined) current = false;
    else if (typeof r.current !== "boolean") {
      codes.push("invalid");
      current = false;
    } else current = r.current;
    const start = r.from;
    let startText: string | null = null;
    if (blankText(start)) codes.push("required");
    else if (typeof start !== "string" || !isIsoDate(stripText(start))) codes.push("invalid");
    else startText = stripText(start);
    const end = r.to;
    let endText: string | null = null;
    if (blankText(end)) {
      if (!current) codes.push("required");
    } else if (current) codes.push("invalid");
    else if (typeof end !== "string" || !isIsoDate(stripText(end))) codes.push("invalid");
    else {
      endText = stripText(end);
      if (startText !== null && endText < startText) codes.push("min_date");
    }
    rows.push({ company, role, from: startText ?? "", to: endText, current });
  }
  if (v.minRows !== undefined && raw.length < v.minRows) codes.push("min_rows");
  return out(codes, rows);
}

function compensation(v: Validation, raw: unknown): Processed {
  if (!isRec(raw)) return out(["invalid"], raw);
  const amount = raw.amount;
  if (typeof amount !== "number" && typeof amount !== "string") return out(["invalid"], raw);
  const n = coerceNumber(amount);
  if (n === null || !Number.isInteger(n)) return out(["invalid"], raw);
  const codes: string[] = [];
  if (n < 0 || (v.min !== undefined && n < v.min)) codes.push("min");
  if (n > COMPENSATION_MAX || (v.max !== undefined && n > v.max)) codes.push("max");
  return out(codes, { amount: n });
}

// ---- entry point ----

export function processAnswer(q: Question, raw: unknown): Processed {
  const v: Validation = q.validation ?? {};
  if (isEmptyAnswer(q.type, raw)) return out(q.required ? ["required"] : [], EMPTY);
  if (typeof raw === "string" && raw.length > TEXT_HARD_MAX) {
    // never scan or echo a huge string (length in UTF-16 units is >= code points, so this is conservative
    // only for strings that are clearly over the cap; exact code point limits are enforced per type)
    if (textLen(raw) > TEXT_HARD_MAX) {
      const text = q.type === "short_text" || q.type === "paragraph" || q.type === "link";
      return out([text ? "max_length" : "invalid"], "");
    }
  }
  let result: Processed;
  if (q.system === "phone") result = phone(raw);
  else {
    switch (q.type) {
      case "short_text":
        result = text(q, v, raw, SHORT_TEXT_MAX);
        break;
      case "paragraph":
        result = text(q, v, raw, PARAGRAPH_MAX);
        break;
      case "link":
        result = link(v, raw);
        break;
      case "number":
        result = number(v, raw);
        break;
      case "linear_scale":
        result = scale(v, raw);
        break;
      case "date":
        result = date(v, raw);
        break;
      case "multiple_choice":
        result = multipleChoice(q, raw);
        break;
      case "dropdown":
        result = dropdown(q, raw);
        break;
      case "checkboxes":
        result = checkboxes(q, v, raw);
        break;
      case "yes_no":
        result = yesNo(v, raw);
        break;
      case "file":
        result = file(v, raw);
        break;
      case "education":
        result = education(v, raw);
        break;
      case "experience":
        result = experience(v, raw);
        break;
      default:
        result = compensation(v, raw);
    }
  }
  return out(dedupe(result.codes), result.cleaned);
}
